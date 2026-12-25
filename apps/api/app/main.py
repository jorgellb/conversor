"""API pública (`api.{{DOMINIO}}`)."""
from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.body_limit import BodyLimit
from app.deps import client_ip, locale_of
from app.routers import admin, ai, billing, health, imports, jobs, me, panel, session, share, signreq, tools
from core.errors import AppError, ErrorCode, message
from core.logs import setup_logging
from core.plans import pass_helps
from core.settings import get_settings
from core.tokens import hash_ip
from core.valkey import get_valkey


log = logging.getLogger("api")


# Los avisos de PayPal no gastan el límite general (llegan todos de unas pocas IP y perder uno es perder un cobro), pero
# cada uno acaba en una llamada a PayPal: tienen su propio tope, muy por encima de lo que manda PayPal por las ventas de un
# minuto. Si aun así lo pasara, el 429 hace que lo repita (hasta 25 veces en 3 días).
WEBHOOK_PATH = "/v1/billing/webhook"
WEBHOOK_PER_MINUTE = 120


def _over_limit(settings, request: Request) -> int:
    """Segundos que faltan para poder seguir si la IP ha pasado de su límite por minuto; 0 si no."""
    webhook = request.url.path == WEBHOOK_PATH
    bucket, limit = ("rlw", WEBHOOK_PER_MINUTE) if webhook else ("rl", settings.RATE_LIMIT_PER_MINUTE)
    now = time.time()
    try:
        r = get_valkey()
        key = f"{bucket}:{hash_ip(settings.ANON_TOKEN_SECRET or 'x', client_ip(request, settings))}:{int(now // 60)}"
        n = r.incr(key)
        if n == 1:
            r.expire(key, 70)
    except Exception:  # noqa: BLE001 - sin Valkey no se bloquea el tráfico
        return 0
    return max(1, 60 - int(now % 60)) if n > limit else 0


HTTP_CODES = {401: ErrorCode.UNAUTHORIZED, 403: ErrorCode.FORBIDDEN, 404: ErrorCode.NOT_FOUND, 405: ErrorCode.NOT_FOUND,
              413: ErrorCode.FILE_TOO_LARGE, 415: ErrorCode.UNSUPPORTED_FORMAT, 429: ErrorCode.RATE_LIMITED}


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.LOG_LEVEL)
    app = FastAPI(title=f"{settings.APP_NAME} API", version="0.1.0", docs_url="/docs" if settings.is_dev else None, redoc_url=None)
    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        request_id = uuid.uuid4().hex[:12]
        if path.startswith("/v1/") and request.method != "OPTIONS":
            # Fuera del bucle de eventos: con Valkey lento, cada petición paraba a todas las demás (D-279).
            wait = await run_in_threadpool(_over_limit, settings, request)
            if wait:
                body = {"error": {"code": "RATE_LIMITED", "message": message("RATE_LIMITED", locale_of(request))}}
                return JSONResponse(body, status_code=429, headers={"Retry-After": str(wait), "X-Request-ID": request_id})
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001 - el navegador recibe el error con sus cabeceras CORS, no «sin conexión»
            log.exception("error sin controlar", extra={"request_id": request_id})
            body = {"error": {"code": "INTERNAL", "message": message("INTERNAL", locale_of(request)), "request_id": request_id}}
            response = JSONResponse(body, status_code=500)
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if path.startswith("/v1/"):
            # Datos personales y enlaces de descarga firmados: que no los guarde ninguna caché intermedia.
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    # Tope del cuerpo por fuera de `guard` (no gasta el límite por minuto) y por dentro de CORS (el 413 lo lleva).
    # Las opciones de un trabajo pueden llegar a MAX_OPTIONS_BYTES; lo demás cabe de sobra en el tope general.
    app.add_middleware(BodyLimit, default=settings.API_MAX_BODY_BYTES,
                       limits={("POST", "/v1/jobs"): max(settings.API_MAX_BODY_BYTES, jobs.MAX_BODY_BYTES)})

    # Después de `guard` para quedar por fuera: así también llevan CORS el 429 y el 500.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.PUBLIC_WEB_URL.rstrip("/")],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "Accept-Language"],
        expose_headers=["Retry-After", "X-Request-ID", "X-File-Name"],
        max_age=600,
    )

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError):
        text = message(exc.code, locale_of(request), exc.detail, exc.extra.get("reset"))
        body = {"error": {"code": exc.code, "message": text, **exc.extra}}
        if pass_helps(exc.code, exc.detail, get_settings().PLANS_FILE):
            body["error"].setdefault("pass", True)
        return JSONResponse(body, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Dónde está el fallo y su tipo estable («missing», «literal_error»…), sin el texto en inglés de Pydantic (D-336).
        body = {"error": {"code": ErrorCode.INVALID_OPTIONS, "message": message("INVALID_OPTIONS", locale_of(request)),
                          "errors": [{"loc": list(e.get("loc", [])), "type": e.get("type")} for e in exc.errors()]}}
        return JSONResponse(body, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        # Rutas que no existen (404), métodos no admitidos (405) y otros de Starlette: con código y texto como los demás,
        # no {"detail": "Not Found"} en inglés.
        code = HTTP_CODES.get(exc.status_code, ErrorCode.INTERNAL if exc.status_code >= 500 else ErrorCode.INVALID_OPTIONS)
        body = {"error": {"code": code, "message": message(code, locale_of(request))}}
        return JSONResponse(body, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    app.include_router(health.make_router(internal=False))
    for module in (tools, session, jobs, me, panel, admin, billing, share, signreq, ai, imports):
        app.include_router(module.router)
    return app


app = create_app()
