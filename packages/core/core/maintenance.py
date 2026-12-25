"""Tareas periódicas de Celery beat (4.5 y 5.3)."""
from __future__ import annotations

import logging
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select, text

from core import disk, queueguard
from core.celeryapp import celery_app
from core.db import session_scope
from core.errors import ErrorCode
from core.external import send_mail
from core.jobs import MAX_ATTEMPTS, MEMORY_ATTEMPTS, expire, scrub, utcnow
from core.models import AnonClient, Job, Share, Upload, UsageDaily
from core.settings import get_settings
from core.storage import Store
from core.valkey import get_valkey

log = logging.getLogger("maintenance")
STALE_SECONDS = 180
# Un trabajo en cola tanto tiempo ha perdido su mensaje (caída de Valkey o fallo al encolar): se manda otra vez, como mucho
# cada media hora. Los que llevan secretos no se pueden reenviar y tardan más en darse por perdidos.
QUEUED_LOST = timedelta(minutes=15)
QUEUED_LOST_SECRETS = timedelta(hours=2)
# Qué servidor de Valkey tenía las colas la última vez. Al reiniciarse vuelve sin ellas o con las de su última copia a disco.
QUEUES_SERVER = "queues:server"
# Registro de uso y de visitantes sin cuenta (política de privacidad).
KEEP_DAYS = 90
BATCH = 500


@celery_app.task(name="core.maintenance.cleanup_expired")
def cleanup_expired() -> dict:
    settings = get_settings()
    store = Store(settings.FILESTORE_PATH)
    r = get_valkey()
    now = utcnow()
    counts = {"jobs": 0, "uploads": 0, "shares": 0}
    while True:
        # Por tandas: un atasco de miles no deja una transacción abierta durante minutos.
        with session_scope() as s:
            jobs = s.scalars(select(Job).where(Job.expires_at < now, Job.status != "expired").limit(BATCH)).all()
            for job in jobs:
                expire(s, r, settings, job)
        counts["jobs"] += len(jobs)
        if len(jobs) < BATCH:
            break
    with session_scope() as s:
        old = now - timedelta(days=KEEP_DAYS)
        counts["old"] = (
            s.execute(delete(UsageDaily).where(UsageDaily.date < old.date())).rowcount
            + s.execute(delete(AnonClient).where(AnonClient.created_at < old, AnonClient.expires_at < now)).rowcount
            + s.execute(delete(Job).where(Job.owner_type == "anon", Job.status == "expired", Job.created_at < old)).rowcount)
        stale_uploads = s.scalars(
            select(Upload).where(
                (Upload.expires_at < now)
                | ((Upload.state == "uploading") & (Upload.created_at < now - timedelta(hours=24)))
                | (Upload.state == "rejected")
            )
        ).all()
        for up in stale_uploads:
            store.remove_upload(up.id)
            disk.release(r, up.id)
            s.delete(up)
            counts["uploads"] += 1
        # 9.4 y 12.5: el texto de los documentos y la caché de IA caducan con los archivos; `ai_requests`, a los 90 días.
        from core.models import AiCache, AiRequest, DocumentText

        counts["ai"] = (s.execute(delete(DocumentText).where(DocumentText.expires_at < now)).rowcount
                        + s.execute(delete(AiCache).where(AiCache.expires_at < now)).rowcount
                        + s.execute(delete(AiRequest).where(AiRequest.created_at < now - timedelta(days=90))).rowcount
                        + s.execute(text("DELETE FROM document_chunks WHERE expires_at < :now"), {"now": now}).rowcount)
        for share in s.scalars(select(Share).where(Share.expires_at < now)).all():
            try:
                import shutil

                shutil.rmtree(store.share_dir(str(share.id)), ignore_errors=True)
            except ValueError:
                pass
            s.delete(share)
            counts["shares"] += 1
    counts["auth"] = _drop_expired_auth()
    with session_scope() as s:
        live = {f"job:{j}" for j in s.scalars(select(Job.id).where(Job.status.in_(("queued", "running"))))}
        live |= set(s.scalars(select(Upload.id).where(Upload.state.in_(("uploading", "ready")))))
    counts["reservations"] = disk.sync(r, live)
    # Solo recuentos: la traza de Celery con «succeeded» está en WARNING para que no salgan argumentos (12.4).
    log.info("cleanup_expired: %s", counts)
    return counts


def _drop_expired_auth() -> int:
    """Sesiones y enlaces de un solo uso caducados de Better Auth: llevan la IP y el navegador, y solo se borraban al usarlos
    (D-279). Sus tablas las crea la web (`migrateauth`): sin ellas no hay nada que hacer."""
    n = 0
    with session_scope() as s:
        for table in ("session", "verification"):
            if s.execute(text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}).scalar() is not None:
                n += s.execute(text(f'DELETE FROM public."{table}" WHERE "expiresAt" < now()')).rowcount
    return n


@celery_app.task(name="core.maintenance.signature_requests")
def signature_requests() -> dict:
    """solicitar-firmas (F4-C2, D-202): pasa los resultados de los trabajos a cada solicitud, avisa al siguiente
    firmante, crea el sellado final, caduca las solicitudes y borra los archivos de las terminadas hace 30 días."""
    from core import signreq
    from core.registry import load_registry

    return signreq.tick(get_settings(), load_registry())


@celery_app.task(name="core.maintenance.requeue_stale")
def requeue_stale() -> int:
    """Reencola (intento nuevo) los trabajos `running` sin latido; al tercer intento, WORKER_LOST."""
    from core.registry import load_registry

    r = get_valkey()
    registry = load_registry()
    n = 0
    limit = utcnow() - timedelta(seconds=STALE_SECONDS)
    server, restarted = _restarted(r)
    with session_scope() as s:
        # Antes que los que han muerto a medias: esos pasan a «en cola» aquí mismo y saldrían dos veces.
        n += _requeue_lost(s, r, registry, restarted)
        for job in s.scalars(select(Job).where(Job.status == "running", Job.heartbeat_at < limit).with_for_update(skip_locked=True)).all():
            if job.attempts >= MAX_ATTEMPTS:
                _give_up(s, r, job, ErrorCode.WORKER_LOST)
                continue
            job.status = "queued"
            spec = registry.get(job.tool)
            if spec is None:
                continue
            # Los secretos no se guardan: un trabajo que llevaba contraseña y muere se marca como fallido.
            if job.has_secrets:
                _give_up(s, r, job, ErrorCode.WORKER_LOST)
                continue
            _send(job, spec)
            n += 1
    r.set(QUEUES_SERVER, server)
    with session_scope() as s:
        queueguard.sync(r, dict(s.execute(select(Job.queue, func.count()).where(Job.status == "queued").group_by(Job.queue)).all()))
    return n


@celery_app.task(name="core.maintenance.job_died")
def job_died(job_id: str, attempt: int, why: str, sealed: str = "") -> str:
    """El worker avisa de que ha muerto el proceso que llevaba ese intento (D-425). Sin esto, el trabajo esperaba tres minutos
    sin latido y se repetía hasta tres veces; a quien había subido un archivo que no cabe en memoria se le decía al final que
    lo intentara más tarde. `why`: «memory», «timeout» o «lost». El sobre cifrado viaja como en el primer envío."""
    from core.registry import load_registry

    code, detail, tries = {"memory": (ErrorCode.LIMIT_EXCEEDED, "memory", MEMORY_ATTEMPTS), "timeout": (ErrorCode.TIMEOUT, None, 1),
                           }.get(why, (ErrorCode.WORKER_LOST, None, MAX_ATTEMPTS))
    r = get_valkey()
    with session_scope() as s:
        job = s.scalar(select(Job).where(Job.id == job_id, Job.status == "running", Job.attempts == attempt).with_for_update())
        if job is None:  # cancelado, caducado o ya en otro intento
            return "descartado"
        spec = load_registry().get(job.tool)
        if attempt >= tries or spec is None or (job.has_secrets and not sealed):
            _give_up(s, r, job, code, detail)
            return "fallido"
        job.status = "queued"
        _send(job, spec, sealed)
        queueguard.on_enqueue(r, job.queue)
    return "reintento"


def _send(job: Job, spec, sealed: str = "") -> None:
    celery_app.send_task("tools.tasks.run_job", args=[str(job.id), job.attempts + 1, sealed], queue=job.queue, priority=job.priority,
                         soft_time_limit=spec.time_limit, time_limit=spec.time_limit + 60)


def _give_up(s, r, job: Job, code: str, detail: str | None = None) -> None:
    job.status, job.error_code, job.message, job.finished_at = "failed", code, detail, utcnow()
    disk.release(r, f"job:{job.id}")
    _settle_ai(s, r, job)
    # Lo que dejó a medias el proceso que murió: puede ser más de lo que ocupaba el archivo.
    shutil.rmtree(Store(get_settings().FILESTORE_PATH).work_dir(str(job.id)), ignore_errors=True)


def _restarted(r) -> tuple[str, datetime | None]:
    """Identidad del servidor de Valkey y, si no es el de la última vez, cuándo arrancó."""
    info = r.info("server")
    same = r.get(QUEUES_SERVER) == info["run_id"]
    return info["run_id"], None if same else utcnow() - timedelta(seconds=int(info["uptime_in_seconds"]))


def _messages(r, queues: set[str]) -> str:
    """Los mensajes que esperan en esas colas y los que ya tiene un worker, en un solo texto: cada uno lleva a la vista el
    identificador de su trabajo. Los que tienen los workers se miran dos veces, por si uno cambia de sitio mientras tanto."""
    steps = celery_app.conf.broker_transport_options["priority_steps"]
    held = r.hvals("unacked")
    waiting = [m for q in queues for p in steps for m in r.lrange(f"{q}:{p}" if p else q, 0, -1)]
    return "\n".join(held + waiting + r.hvals("unacked"))


def _requeue_lost(s, r, registry, restarted: datetime | None = None) -> int:
    """Trabajos en cola cuyo mensaje se perdió: sin esto se quedaban así hasta caducar y la idempotencia impedía repetirlos
    (D-277). Un duplicado no hace daño: `start_attempt` lo descarta. Los de solicitar-firmas los reenvía `signreq`.
    Si Valkey se ha reiniciado, los de antes que ya no están en su cola se mandan sin esperar a echarlos en falta (D-369)."""
    n = 0
    since = func.coalesce(Job.heartbeat_at, Job.created_at)
    now = utcnow()
    before = max(now - QUEUED_LOST, restarted) if restarted else now - QUEUED_LOST
    jobs = s.scalars(select(Job).where(Job.status == "queued", since < before, Job.expires_at > now,
                                       Job.owner_type != "request").with_for_update(skip_locked=True).limit(BATCH)).all()
    messages = _messages(r, {j.queue for j in jobs}) if restarted and jobs else ""
    for job in jobs:
        spec = registry.get(job.tool)
        if spec is None:
            continue
        waiting_since = job.heartbeat_at or job.created_at
        lost = restarted is not None and waiting_since < restarted and str(job.id) not in messages
        if not lost and waiting_since > now - QUEUED_LOST:
            continue
        if job.has_secrets:
            if lost or waiting_since < now - QUEUED_LOST_SECRETS:
                _give_up(s, r, job, ErrorCode.WORKER_LOST)
            continue
        if not r.set(f"requeue:{job.id}:{job.attempts}", "1", nx=not lost, ex=1800):
            continue
        _send(job, spec)
        n += 1
    return n


@celery_app.task(name="core.maintenance.disk_alert")
def disk_alert() -> bool:
    settings = get_settings()
    r = get_valkey()
    st = disk.status(r, Path(settings.FILESTORE_PATH), settings.DISK_MAX_USAGE_PERCENT, settings.DISK_MIN_FREE_GB)
    if st.guard_active and r.set("alert:disk", "1", nx=True, ex=3600):
        try:
            send_mail(settings.SMTP_URL, settings.MAIL_FROM, settings.admin_emails,
                      f"[{settings.APP_NAME}] Guarda de disco activa",
                      f"Uso {st.usage_percent:.1f} %, libre {st.free / disk.GB:.1f} GB, reservado {st.reserved / disk.GB:.2f} GB.")
        except Exception:
            r.delete("alert:disk")  # si no ha salido, se intenta en la siguiente pasada y no dentro de una hora
            raise
    return st.guard_active


@celery_app.task(name="core.maintenance.find_orphans")
def find_orphans() -> dict:
    """Directorios de trabajos sin fila y filas vivas sin directorio."""
    settings = get_settings()
    store = Store(settings.FILESTORE_PATH)
    jobs_root = Path(settings.FILESTORE_PATH) / "jobs"
    removed_dirs = 0
    with session_scope() as s:
        live = {str(j) for j in s.scalars(select(Job.id).where(Job.status.in_(("queued", "running", "succeeded")))).all()}
        if jobs_root.exists():
            for d in jobs_root.iterdir():
                if d.is_dir() and d.name not in live and time.time() - d.stat().st_mtime > 3600:
                    store.remove_job(d.name)
                    removed_dirs += 1
        missing = 0
        for job in s.scalars(select(Job).where(Job.status == "succeeded")).all():
            if not store.job_dir(str(job.id)).exists():
                scrub(s, job)
                job.status = "expired"
                missing += 1
    return {"removed_dirs": removed_dirs, "expired_without_files": missing}


def _settle_ai(session, r, job: Job) -> None:
    # Por la reserva y no por la clase de coste: imagen-a-excel reserva una petición y cuenta como tarea pesada (D-161).
    if (job.ai_reserved or 0) > (job.ai_used or 0):
        from core.ai.client import settle_job

        settle_job(session, r, get_settings(), job)
