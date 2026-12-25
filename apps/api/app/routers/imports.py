"""Añadir un archivo desde un enlace (D-298).

La web no puede leer un archivo de otro servidor (CORS), así que lo descarga la API y se lo pasa tal cual: no se guarda
ni se mira. Para que no sirva de pasarela abierta hace falta sesión (la anónima pide Turnstile), hay un máximo por hora
y el tamaño es el de un archivo del plan. La respuesta sale como descarga de bytes sin tipo, nunca como una página.
"""
from __future__ import annotations

import logging
import time
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.deps import current_owner, db, settings_dep, valkey_dep
from core import remote
from core.errors import AppError, ErrorCode
from core.jobs import Owner, load_plan
from core.settings import Settings

log = logging.getLogger("api.import")
router = APIRouter(prefix="/v1/import", tags=["importar"])


class UrlIn(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


def _allow(r, owner: Owner, per_hour: int) -> bool:
    key = f"import:url:{owner.key}:{int(time.time() // 3600)}"
    try:
        used = r.incr(key)
        if used == 1:
            r.expire(key, 3700)
    except Exception:  # noqa: BLE001 - sin Valkey queda el límite por minuto de toda la API
        return True
    return used <= per_hour


@router.post("/url")
async def import_url(body: UrlIn, owner: Owner = Depends(current_owner), session: Session = Depends(db, scope="function"),
                     settings: Settings = Depends(settings_dep), r=Depends(valkey_dep)):
    if not settings.IMPORT_URL_ENABLED:
        raise AppError(ErrorCode.NOT_FOUND, status=404)
    if not await run_in_threadpool(_allow, r, owner, settings.IMPORT_URL_PER_HOUR):
        raise AppError(ErrorCode.RATE_LIMITED, status=429)
    plan = await run_in_threadpool(load_plan, session, owner.plan_id, settings)
    host = urlsplit(body.url if "://" in body.url else f"https://{body.url}").hostname or "?"
    try:
        remote_file = await remote.open_remote(body.url, max_bytes=plan.max_file_bytes, proxy=settings.EGRESS_WEB_URL)
    except remote.RemoteError as exc:
        # Solo el servidor: la dirección entera puede llevar una clave de quien la comparte.
        log.info("enlace no descargado", extra={"host": host, "reason": exc.reason, "detail": str(exc)})
        if exc.reason == "too_large":
            raise AppError(ErrorCode.FILE_TOO_LARGE, status=413, extra={"pass": owner.plan_id != "pro"}) from exc
        raise AppError(ErrorCode.URL_UNREACHABLE, status=422) from exc
    log.info("enlace descargado", extra={"host": host, "size": remote_file.size, "owner": owner.type})
    name = quote(remote_file.name, safe="")
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{name}", "X-File-Name": name}
    if remote_file.size is not None:
        headers["Content-Length"] = str(remote_file.size)
    return StreamingResponse(remote_file.chunks(), media_type="application/octet-stream", headers=headers)
