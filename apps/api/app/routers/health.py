"""Vida y preparación (9.1). /readyz devuelve 503 si algo crítico falla.

La API pública solo dice si está lista: el detalle (qué secretos sobran, el disco, las esperas de las colas) lo da la API
interna, que no tiene dominio, y en desarrollo las dos.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
import time
from pathlib import Path

import httpx
from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.deps import registry_dep, settings_dep, valkey_dep
from core import disk, queueguard
from core.db import get_engine
from core.envguard import violations
from core.registry import Registry
from core.settings import Settings

log = logging.getLogger("api")

# Segundos que vale un resultado: cada comprobación abre la base de datos, Valkey y Gotenberg, y la ruta es pública.
READY_TTL = 5


def pg_dump_matches(settings: Settings) -> bool | None:
    """Comprueba que `pg_dump` es de la misma versión mayor que el servidor (4.6). None si no aplica."""
    if settings.SERVICE_ROLE != "apiint" or not shutil.which("pg_dump"):
        return None
    out = subprocess.run(["pg_dump", "--version"], capture_output=True, text=True, timeout=10).stdout
    client_major = out.strip().split()[-1].split(".")[0]
    with get_engine().connect() as conn:
        server_major = str(conn.execute(text("SHOW server_version_num")).scalar())[:2]
    return client_major == server_major


def readiness(settings: Settings, r, registry: Registry) -> tuple[bool, dict]:
    checks: dict = {}
    ok = True
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"error: {type(exc).__name__}"
        ok = False
    try:
        r.ping()
        checks["valkey"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["valkey"] = f"error: {type(exc).__name__}"
        ok = False
    if ok:
        st = disk.status(r, Path(settings.FILESTORE_PATH), settings.DISK_MAX_USAGE_PERCENT, settings.DISK_MIN_FREE_GB)
        checks["disk"] = st.as_dict()
        queues = sorted({s.queue for s in registry.server_tools() if s.queue})
        checks["queues"] = {q: int(queueguard.estimated_wait(r, q, q.split(".")[0])) for q in queues}
    bad_env = violations(settings.SERVICE_ROLE)
    checks["secrets"] = "ok" if not bad_env else {"no_permitidas": bad_env}
    # En desarrollo todos los servicios leen .env.example: se informa, pero solo bloquea en producción.
    ok = ok and (not bad_env or settings.is_dev)
    if settings.SERVICE_ROLE in ("api", "apiint"):
        try:
            resp = httpx.get(f"{settings.GOTENBERG_URL.rstrip('/')}/health", timeout=3)
            checks["gotenberg"] = "ok" if resp.status_code == 200 else f"http {resp.status_code}"
        except httpx.HTTPError:
            checks["gotenberg"] = "no disponible"
    match = pg_dump_matches(settings) if checks["database"] == "ok" else None
    if match is not None:
        checks["pg_dump"] = "ok" if match else "versión distinta del servidor"
        ok = ok and match
    return ok, checks


def _check() -> tuple[bool, dict]:
    try:
        ok, checks = readiness(settings_dep(), valkey_dep(), registry_dep())
    except Exception as exc:  # noqa: BLE001 - lo que no se puede comprobar no está listo; sin esto, un 500 en cada llamada
        log.exception("/readyz: la comprobación ha fallado")
        return False, {"error": type(exc).__name__}
    if not ok:
        # Fuera no se dice por qué: quien opera el servidor lo ve aquí (nombres de variables, nunca su valor).
        log.warning("/readyz: no listo: %s", json.dumps(checks, ensure_ascii=False))
    return ok, checks


def make_router(internal: bool) -> APIRouter:
    """Las rutas de salud de una API, con su propio resultado guardado. `internal`: con el detalle también en producción."""
    router = APIRouter(tags=["salud"])
    lock = asyncio.Lock()
    last: tuple[float, bool, dict] | None = None

    @router.get("/healthz")
    def healthz():
        return {"ok": True}

    # Asíncrona y sin dependencias: con el resultado guardado no gasta ningún hilo, y con él caducado, uno para todas las
    # peticiones que esperan.
    @router.get("/readyz")
    async def readyz():
        nonlocal last
        async with lock:
            if last is None or time.monotonic() - last[0] >= READY_TTL:
                result = await run_in_threadpool(_check)
                last = (time.monotonic(), *result)
            _, ok, checks = last
        detail = {"checks": checks} if internal or settings_dep().is_dev else {}
        return JSONResponse({"ok": ok, **detail}, status_code=200 if ok else 503)

    return router
