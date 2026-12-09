"""Subidas y trabajos (5.1 y 9.1)."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import current_owner, db, locale_of, registry_dep, settings_dep, valkey_dep
from core import disk, quotas
from core.db import get_sessionmaker
from core.errors import AppError, ErrorCode
from core.jobs import Owner, create_job, enqueue, public_view, scrub, settle_unstarted, utcnow
from core.models import Job, Upload
from core.registry import Registry
from core.settings import Settings
from core.storage import Store

router = APIRouter(prefix="/v1", tags=["trabajos"])
log = logging.getLogger("api")
MAX_OPTIONS_BYTES = 1024 * 1024
# Cuerpo de POST /v1/jobs: las opciones llegan casi con el mismo tamaño con que se miden, más herramienta e ids (D-341).
MAX_BODY_BYTES = MAX_OPTIONS_BYTES + 256 * 1024
FINAL = {"succeeded", "failed", "cancelled", "expired"}

# Sustituible en pruebas para ejecutar los trabajos de forma síncrona.
ENQUEUE = {"fn": None}


def _celery():
    from core.celeryapp import celery_app

    return celery_app


class JobIn(BaseModel):
    tool: str = Field(max_length=80)
    # Vacía solo en las herramientas que no reciben archivos (web-a-pdf).
    upload_ids: list[str] = Field(default_factory=list, max_length=200)
    options: dict = Field(default_factory=dict)
    ai_consent: bool | None = None

    @field_validator("options")
    @classmethod
    def _size(cls, value: dict) -> dict:
        if len(json.dumps(value, ensure_ascii=False).encode()) > MAX_OPTIONS_BYTES:
            raise ValueError("opciones demasiado grandes")
        return value


def _get_job(session: Session, job_id: str, owner: Owner) -> Job:
    try:
        uuid.UUID(job_id)
    except ValueError as exc:
        raise AppError(ErrorCode.NOT_FOUND, status=404) from exc
    job = session.get(Job, job_id)
    if job is None or job.owner_type != owner.type or job.owner_id != owner.id:
        raise AppError(ErrorCode.NOT_FOUND, status=404)
    return job


@router.get("/uploads/{upload_id}")
def upload_state(upload_id: str, owner: Owner = Depends(current_owner), session: Session = Depends(db, scope="function")):
    up = session.get(Upload, upload_id)
    if up is None or up.owner_type != owner.type or up.owner_id != owner.id:
        raise AppError(ErrorCode.NOT_FOUND, status=404)
    return {"id": up.id, "state": up.state, "size": up.size, "detected": up.detected_ext}


@router.post("/jobs", status_code=201)
def post_job(body: JobIn, request: Request, owner: Owner = Depends(current_owner), session: Session = Depends(db, scope="function"),
             registry: Registry = Depends(registry_dep), settings: Settings = Depends(settings_dep), r=Depends(valkey_dep)):
    job, sealed, reused = create_job(session, r, settings, registry, owner, body.tool, body.upload_ids, body.options,
                                     locale_of(request), body.ai_consent)
    try:
        session.commit()
    except Exception:
        if not reused and job.ai_reserved:
            from core.ai.budget import release

            release(r, settings, job.ai_reserved)
        raise
    if not reused:
        spec = registry.require(job.tool)
        if ENQUEUE["fn"] is not None:
            ENQUEUE["fn"](job, sealed, spec)
        else:
            try:
                enqueue(_celery(), r, job, sealed, spec)
            except Exception as exc:  # noqa: BLE001 - Valkey caído: el trabajo no puede quedarse «en cola» para siempre
                log.exception("no se ha podido encolar", extra={"job_id": str(job.id)})
                _undo(session, r, settings, owner, job)
                raise AppError(ErrorCode.QUEUE_FULL, status=503, detail="enqueue") from exc
    session.refresh(job)
    return public_view(job, settings, locale_of(request))


def _undo(session: Session, r, settings: Settings, owner: Owner, job: Job) -> None:
    """Deshace un trabajo que no se ha podido encolar: ni ocupa la clave de idempotencia ni gasta cuota (D-277)."""
    owners = [(owner.type, owner.id)] + ([("ip", owner.ip_hash)] if owner.type == "anon" and owner.ip_hash else [])
    quotas.refund_task(session, owners, job.cost_class)
    Store(settings.FILESTORE_PATH).remove_job(str(job.id))
    try:
        disk.release(r, f"job:{job.id}")
        settle_unstarted(session, r, settings, job)
    except Exception:  # noqa: BLE001 - sin Valkey no se puede soltar; caduca solo
        log.warning("reservas sin soltar", extra={"job_id": str(job.id)})
    job.status, job.error_code, job.finished_at = "failed", ErrorCode.WORKER_LOST, utcnow()
    session.commit()


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request, owner: Owner = Depends(current_owner), session: Session = Depends(db, scope="function"),
            settings: Settings = Depends(settings_dep)):
    return public_view(_get_job(session, job_id, owner), settings, locale_of(request))


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request, owner: Owner = Depends(current_owner), settings: Settings = Depends(settings_dep),
                     session: Session = Depends(db, scope="function")):
    _get_job(session, job_id, owner)
    locale = locale_of(request)

    def snapshot(last: tuple | None) -> tuple[tuple | None, dict | None]:
        """Solo si algo ha cambiado se lee el trabajo entero, con sus archivos: son tres consultas más (D-279)."""
        s = get_sessionmaker()()
        try:
            row = s.execute(select(Job.status, Job.progress, Job.message).where(Job.id == job_id)).first()
            if row is None:
                return None, None  # la cuenta o el historial se han borrado mientras tanto
            key = (row.status, round(row.progress or 0, 3), row.message)
            if key == last:
                return key, None
            job = s.get(Job, job_id)
            return key, public_view(job, settings, locale) if job is not None else None
        finally:
            s.close()

    async def stream():
        last = None
        idle = waited = 0.0
        while True:
            if await request.is_disconnected():
                return
            key, view = await run_in_threadpool(snapshot, last)
            if key is None:
                return
            if view is not None:
                last = key
                idle = 0.0
                yield f"event: job\ndata: {json.dumps(view, ensure_ascii=False)}\n\n"
                if view["status"] in FINAL:
                    return
            # Las tareas largas no necesitan mirarse cada segundo.
            pause = 1.0 if waited < 60 else 2.0
            await asyncio.sleep(pause)
            idle += pause
            waited += pause
            if idle >= 15:
                idle = 0.0
                yield ": latido\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.delete("/jobs/{job_id}")
def delete_job(job_id: str, owner: Owner = Depends(current_owner), session: Session = Depends(db, scope="function"),
               settings: Settings = Depends(settings_dep), r=Depends(valkey_dep)):
    job = _get_job(session, job_id, owner)
    Store(settings.FILESTORE_PATH).remove_job(str(job.id))
    disk.release(r, f"job:{job.id}")
    settle_unstarted(session, r, settings, job)
    live = job.status in ("queued", "running")
    if not live:
        scrub(session, job)
    job.status = "cancelled" if live else "expired"
    return {"ok": True}
