"""Ciclo de vida de los trabajos (5.1 y 5.3): creación, intentos, latidos y vista pública."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from core import disk, queueguard, quotas
from core.errors import AppError, ErrorCode, file_detail, mb_detail
from core.filetype import LOCKABLE, Detected, family_of, matches, normalize_ext, office_locked
from core.flags import is_tool_enabled
from core.models import FeatureFlag, Job, JobInput, JobOutput, Plan, Profile, Upload
from core.plans import PlanLimits, load_plans_file, pass_helps
from core.registry import Registry, ToolSpec, load_precheck
from core.secretbox import seal
from core.settings import Settings
from core.storage import Store
from core.tokens import owner_key, sign_download

LIVE_STATUSES = ("queued", "running", "succeeded")
MAX_ATTEMPTS = 3
MEMORY_ATTEMPTS = 2  # si no cabe en memoria: uno más, por si la gastaban los trabajos de al lado (D-425)


@dataclass
class Owner:
    type: str
    id: str
    plan_id: str
    is_admin: bool = False
    ip_hash: str | None = None
    email: str | None = None
    email_verified: bool = False
    # Cuándo se entró en la cuenta (reclamación `auth_time` del JWT, segundos desde 1970); None si el JWT no lo dice.
    auth_time: float | None = None

    @property
    def key(self) -> str:
        return owner_key(self.type, self.id)

    @property
    def is_pro(self) -> bool:
        return self.plan_id == "pro"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def load_plan(session: Session, plan_id: str, settings: Settings) -> PlanLimits:
    row = session.get(Plan, plan_id)
    if row is not None:
        return PlanLimits(name=row.name, id=plan_id, **{k: v for k, v in row.limits.items() if k not in ("name", "id")})
    return load_plans_file(settings.PLANS_FILE)[plan_id]


def db_flags(session: Session) -> dict[str, bool]:
    return {f.slug: f.enabled for f in session.scalars(select(FeatureFlag)).all()}


def ensure_enabled(session: Session, spec: ToolSpec) -> None:
    if not is_tool_enabled(spec.slug_es, db_flags(session), default=spec.default_enabled):
        raise AppError(ErrorCode.TOOL_DISABLED, status=403)


def canonical_options(options: dict) -> str:
    return json.dumps(options, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def idempotency_key(owner: Owner, tool: str, options: dict, input_hashes: list[str], secrets: dict | None = None,
                    secret_key: str = "") -> str:
    """Los secretos entran con un HMAC: con otra contraseña es otro trabajo (si no, se devolvía el archivo cifrado con la
    anterior, D-277) y la clave guardada no sirve para adivinarlos."""
    parts = [owner.key, tool, canonical_options(options), *sorted(input_hashes)]
    if secrets:
        parts.append(hmac.new(f"idempotencia|{secret_key}".encode(), canonical_options(secrets).encode(), hashlib.sha256).hexdigest())
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def scrub(session: Session, job: Job) -> None:
    """Al caducar, del trabajo solo quedan metadatos: herramienta, fecha, tamaño y estado (política de privacidad, D-277)."""
    job.options = {}
    job.message = None
    job.outputs.clear()
    for item in job.inputs:
        item.name = item.path = ""
        item.sha256 = ""


def expire(session: Session, r, settings: Settings, job: Job) -> None:
    """Caduca un trabajo: borra sus archivos, suelta el disco reservado y, si no llegó a empezar, su reserva de IA."""
    Store(settings.FILESTORE_PATH).remove_job(str(job.id))
    disk.release(r, f"job:{job.id}")
    settle_unstarted(session, r, settings, job)
    scrub(session, job)
    job.status = "expired"


def settle_unstarted(session: Session, r, settings: Settings, job: Job) -> None:
    """Lo que tenía pendiente un trabajo en cola que no se va a ejecutar. De los que están en marcha se ocupa el worker."""
    if job.status != "queued":
        return
    queueguard.on_start(r, job.queue)
    if (job.ai_reserved or 0) > (job.ai_used or 0):
        from core.ai.client import settle_job

        settle_job(session, r, settings, job)


def validate_options(spec: ToolSpec, raw: dict | None) -> tuple[dict, dict]:
    """Valida contra el options_schema y separa los secretos (nunca se guardan en claro)."""
    try:
        model = spec.options.model_validate(raw or {})
    except ValidationError as exc:
        # Dónde y qué tipo de fallo, como la validación de la API (D-336): sin `input`, que devolvería lo enviado (una
        # contraseña de `secret_fields` demasiado larga), ni el `msg` en inglés de Pydantic.
        errors = [{"loc": list(e.get("loc", [])), "type": e.get("type")} for e in exc.errors(include_url=False)]
        raise AppError(ErrorCode.INVALID_OPTIONS, status=422, extra={"errors": errors}) from exc
    data = model.model_dump(mode="json")
    secrets = {k: data.pop(k) for k in spec.secret_fields if data.get(k)}
    for k in spec.secret_fields:
        data.pop(k, None)
    return data, secrets


def _rejected(up: Upload, path: Path) -> AppError:
    """Subida que no corresponde a la herramienta: vacía, cortada o con otro contenido que el de su extensión, con su
    nombre (como `checkInputs` en el navegador, D-349)."""
    if not up.size:
        return AppError(ErrorCode.UNSUPPORTED_FORMAT, status=415, detail=file_detail("file_empty", up.original_name))
    if not up.detected_ext:
        # Ni lo que dice su extensión ni otro tipo conocido: un CSV, STL o GPX cortado con basura detrás, o un
        # archivo que no es lo que dice. El código sigue siendo el de formato; el texto nombra el archivo.
        return AppError(ErrorCode.UNSUPPORTED_FORMAT, status=415, detail=file_detail("file_damaged", up.original_name))
    declared = normalize_ext(Path(up.original_name).suffix)
    if up.detected_ext == "zip" and family_of(declared) == "zip" and not zipfile.is_zipfile(path):
        # Un DOCX, XLSX, ODT o EPUB cortado empieza como un ZIP, pero le falta el índice del final.
        return AppError(ErrorCode.CORRUPT_FILE, status=422, detail=file_detail("file_damaged", up.original_name))
    kind = {"ole2": "Office 97-2003", "iwork": "iWork"}.get(up.detected_ext, up.detected_ext.upper())
    return AppError(ErrorCode.UNSUPPORTED_FORMAT, status=415, detail=file_detail("wrong_type", up.original_name, kind))


def create_job(
    session: Session,
    r,
    settings: Settings,
    registry: Registry,
    owner: Owner,
    tool_slug: str,
    upload_ids: list[str],
    raw_options: dict | None,
    locale: str = "es",
    ai_consent: bool | None = None,
) -> tuple[Job, str, bool]:
    """Crea y deja listo para encolar un trabajo. Devuelve (trabajo, secretos sellados, reutilizado)."""
    spec = registry.require(tool_slug)
    if not spec.runs_on_server:
        raise AppError(ErrorCode.INVALID_OPTIONS, status=400, detail="browser_tool")
    ensure_enabled(session, spec)
    options, secrets = validate_options(spec, raw_options)
    plan = load_plan(session, owner.plan_id, settings)

    # Lo ligero es gratis; lo pesado, la IA y el vídeo piden el pase de 24 h (D-273), antes de mirar archivos o cuotas.
    if settings.PASS_REQUIRED and not owner.is_pro and spec.needs_pass(options):
        raise AppError(ErrorCode.PASS_REQUIRED, status=402, detail="pass_required",
                       extra={"cost_class": spec.cost_for(options), "price_cents": settings.PASS_PRICE_CENTS,
                              "hours": settings.PASS_HOURS, "account": owner.type == "user"})
    if spec.needs_video and not plan.video:
        raise AppError(ErrorCode.LIMIT_EXCEEDED, status=403, detail="video_plan")
    if spec.inputs and not upload_ids:
        raise AppError(ErrorCode.INVALID_OPTIONS, status=400, detail="no_files")
    if not spec.inputs and upload_ids:
        raise AppError(ErrorCode.INVALID_OPTIONS, status=400, detail="no_inputs")
    max_files = min(plan.files_per_task, spec.max_files or plan.files_per_task)
    if len(upload_ids) > max_files:
        most = load_plan(session, "pro", settings).files_per_task
        raise AppError(ErrorCode.TOO_MANY_FILES, status=400,
                       extra={"max": max_files, "pass": max_files < len(upload_ids) <= min(most, spec.max_files or most)})

    if len(set(upload_ids)) != len(upload_ids):
        raise AppError(ErrorCode.INVALID_OPTIONS, status=400, detail="upload_repeated")
    uploads = session.scalars(select(Upload).where(Upload.id.in_(upload_ids)).with_for_update()).all()
    by_id = {u.id: u for u in uploads}
    ordered: list[Upload] = []
    for uid in upload_ids:
        up = by_id.get(uid)
        if up is None or up.owner_type != owner.type or up.owner_id != owner.id:
            raise AppError(ErrorCode.NOT_FOUND, status=404, detail="upload_missing")
        if up.state == "rejected":
            raise _rejected(up, Store(settings.FILESTORE_PATH).upload_path(up.id))
        if up.state != "ready":
            raise AppError(ErrorCode.NOT_FOUND, status=409, detail="upload_unfinished")
        declared = Path(up.original_name).suffix
        detected = Detected(up.detected_ext or "", family_of(up.detected_ext or ""))
        if not matches(detected, declared, spec.inputs):
            raise _rejected(up, Store(settings.FILESTORE_PATH).upload_path(up.id))
        if up.detected_ext in LOCKABLE and "contrasena" not in spec.secret_fields:
            # Sin sitio donde escribir la contraseña, se dice ya y con su nombre, no después de la cola (D-480).
            path = Store(settings.FILESTORE_PATH).upload_path(up.id)
            if path.exists() and office_locked(path):
                raise AppError(ErrorCode.PASSWORD_REQUIRED, status=422, detail=file_detail("file_locked", up.original_name))
        if up.size > plan.max_file_bytes:
            raise AppError(ErrorCode.FILE_TOO_LARGE, status=413, detail=mb_detail("upload_mb", up.size, plan.max_file_bytes))
        ordered.append(up)
    if (task_bytes := sum(u.size for u in ordered)) > plan.max_task_bytes:
        raise AppError(ErrorCode.FILE_TOO_LARGE, status=413, detail=mb_detail("task_mb", task_bytes, plan.max_task_bytes))

    key = idempotency_key(owner, spec.slug_es, options, [u.sha256 or "" for u in ordered], secrets, settings.JOB_SECRETS_KEY)
    # Dos envíos iguales a la vez (doble clic): el segundo espera al primero y reutiliza su trabajo.
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": key})
    existing = session.scalars(
        select(Job).where(Job.idempotency_key == key, Job.status.in_(LIVE_STATUSES), Job.expires_at > utcnow())
    ).first()
    store = Store(settings.FILESTORE_PATH)
    if existing is not None and (existing.status != "succeeded" or all(Path(o.path).exists() for o in existing.outputs)):
        for up in ordered:
            store.remove_upload(up.id)
            disk.release(r, up.id)
            session.delete(up)
        return existing, "", True
    if existing is not None:
        # Resultado borrado del disco: el trabajo antiguo deja de ocupar la clave de idempotencia.
        scrub(session, existing)
        existing.status = "expired"
        session.flush()

    check = load_precheck(spec)
    if check is not None:
        # Antes de contar la tarea: lo que se rechaza aquí no gasta cuota (9.3).
        check(settings, plan, owner.type, options, [store.upload_path(u.id) for u in ordered],
              locale="en" if locale == "en" else "es")

    owners = [(owner.type, owner.id)]
    if owner.type == "anon" and owner.ip_hash:
        owners.append(("ip", owner.ip_hash))
    cost_class = spec.cost_for(options)
    quotas.count_task(session, owners, plan, cost_class)
    group, queue = spec.target(options)
    queueguard.check(r, queue, group, settings.queue_wait_limit(group), owner.is_pro)
    ai_reserved = 0
    if spec.ai is not None and spec.ai.used_by(options):
        from core.ai.jobs import prepare

        # Lo último antes de crear el trabajo: la reserva en Valkey no se deshace con la transacción (6.3).
        ai_reserved = prepare(session, r, settings, spec, owner.type, owner.id, plan, options, ai_consent, files=len(ordered))

    moved: list[tuple[Path, Path]] = []
    try:
        job = _insert_job(session, r, store, settings, owner, spec, plan, options, secrets, locale, key, group, queue,
                          cost_class, ai_reserved, ordered, moved)
    except Exception:
        # La transacción se deshace, pero los archivos movidos y la reserva de IA en Valkey no: se devuelven.
        for src, dst in moved:
            if dst.exists():
                os.replace(dst, src)
        if ai_reserved:
            from core.ai.budget import release

            release(r, settings, ai_reserved)
        raise
    sealed = seal(settings.JOB_SECRETS_KEY, secrets) if secrets else ""
    return job, sealed, False


def retention_hours(session: Session, owner: Owner, plan: PlanLimits) -> int:
    """Horas que se guardan los resultados: las del plan o menos, si la cuenta lo ha pedido (D-279)."""
    profile = session.get(Profile, owner.id) if owner.type == "user" else None
    wanted = profile.retention_hours if profile is not None else None
    return min(plan.retention_hours, wanted) if wanted else plan.retention_hours


def _insert_job(session, r, store: Store, settings: Settings, owner: Owner, spec: ToolSpec, plan: PlanLimits, options: dict,
                secrets: dict, locale: str, key: str, group: str, queue: str, cost_class: str, ai_reserved: int,
                ordered: list[Upload], moved: list[tuple[Path, Path]]) -> Job:
    job = Job(
        id=uuid.uuid4(),
        owner_type=owner.type,
        owner_id=owner.id,
        plan_id=plan.id,
        tool=spec.slug_es,
        options=options,
        status="queued",
        worker_group=group,
        queue=queue,
        priority=plan.priority,
        cost_class=cost_class,
        idempotency_key=key,
        attempts=0,
        has_secrets=bool(secrets),
        locale="en" if locale == "en" else "es",
        expires_at=utcnow() + timedelta(hours=retention_hours(session, owner, plan)),
        ai_reserved=ai_reserved,
        ai_used=0,
    )
    session.add(job)
    session.flush()
    for i, up in enumerate(ordered):
        dst = store.move_upload_to_job(up.id, str(job.id), i, up.original_name)
        moved.append((store.upload_path(up.id), dst))
        session.add(JobInput(job_id=job.id, position=i, name=up.original_name, path=str(dst), size=up.size,
                             mime=up.detected_mime or "application/octet-stream", ext=up.detected_ext or "",
                             sha256=up.sha256 or ""))
        up.state = "consumed"
    session.flush()
    job.reserved_bytes = disk.transfer(r, [u.id for u in ordered], f"job:{job.id}")
    return job


def enqueue(celery_app, r, job: Job, sealed: str, spec: ToolSpec) -> None:
    celery_app.send_task(
        "tools.tasks.run_job",
        args=[str(job.id), job.attempts + 1, sealed],
        queue=job.queue,
        priority=job.priority,
        soft_time_limit=spec.time_limit,
        time_limit=spec.time_limit + 60,
    )
    queueguard.on_enqueue(r, job.queue)


def start_attempt(session: Session, job_id: str, attempt: int) -> bool:
    """Marca el intento como en curso. Devuelve False si es un duplicado o un intento antiguo."""
    res = session.execute(
        text(
            """
            UPDATE jobs SET attempts = :a, status = 'running', heartbeat_at = now(),
                   started_at = COALESCE(started_at, now()), message = NULL
            WHERE id = :id AND attempts = :a - 1 AND status IN ('queued', 'running')
            """
        ),
        {"id": job_id, "a": attempt},
    )
    return res.rowcount == 1


def heartbeat(session: Session, job_id: str, progress: float | None = None, message: str | None = None) -> None:
    values: dict = {"heartbeat_at": utcnow()}
    if progress is not None:
        values["progress"] = max(0.0, min(1.0, progress))
    if message is not None:
        values["message"] = message[:300]
    session.execute(update(Job).where(Job.id == job_id, Job.status == "running").values(**values))


def _mine(job_id: str, attempt: int):
    """El trabajo sigue en marcha y en este intento: ni cancelado, ni caducado, ni reencolado con otro intento (D-277)."""
    return (Job.id == job_id, Job.status == "running", Job.attempts == attempt)


def complete(session: Session, job_id: str, attempt: int, outputs: list[dict]) -> bool:
    """Termina el intento. Devuelve False, sin tocar nada, si el trabajo ya no es suyo."""
    done = session.execute(update(Job).where(*_mine(job_id, attempt)).values(status="succeeded", progress=1.0, finished_at=utcnow()))
    if done.rowcount != 1:
        return False
    job = session.get(Job, job_id)
    for i, o in enumerate(outputs):
        session.add(JobOutput(job_id=job.id, position=i, name=o["name"], filename=Path(o["path"]).name, path=str(o["path"]),
                              size=o["size"], mime=o["mime"], sha256=o["sha256"], note=o.get("note")))
    return True


def requeue(session: Session, job_id: str, attempt: int, **values) -> bool:
    """Vuelve a la cola (reintento o etapa siguiente) si el trabajo sigue siendo de este intento."""
    return session.execute(update(Job).where(*_mine(job_id, attempt)).values(status="queued", **values)).rowcount == 1


def fail(session: Session, job_id: str, attempt: int, code: str, message: str | None = None) -> bool:
    return session.execute(
        update(Job).where(*_mine(job_id, attempt)).values(status="failed", error_code=code, finished_at=utcnow(), message=(message or "")[:300] or None)
    ).rowcount == 1


def _reset(code: str | None, settings: Settings) -> str | None:
    if code != ErrorCode.AI_BUDGET_EXHAUSTED:
        return None
    from core.ai.budget import reset_local

    return reset_local(settings)


def public_view(job: Job, settings: Settings, locale: str = "es") -> dict:
    from core.errors import message as err_message

    owner = owner_key(job.owner_type, job.owner_id)
    ttl = settings.DOWNLOAD_TOKEN_MINUTES * 60
    outputs = []
    if job.status == "succeeded":
        for o in job.outputs:
            token = sign_download(settings.FILE_TOKEN_SECRET, str(job.id), o.filename, owner, ttl)
            outputs.append({
                "name": o.name,
                "size": o.size,
                "mime": o.mime,
                "note": o.note,
                "url": f"{settings.PUBLIC_FILES_URL.rstrip('/')}/d/{job.id}/{o.filename}?t={token}",
                "url_expires_in": ttl,
            })
    return {
        "id": str(job.id),
        "tool": job.tool,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "error": {"code": job.error_code, "message": err_message(job.error_code, locale, job.message, _reset(job.error_code, settings)),
                  "pass": pass_helps(job.error_code, job.message, settings.PLANS_FILE)}
        if job.error_code else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "expires_at": job.expires_at.isoformat() if job.expires_at else None,
        "inputs": [{"name": i.name, "size": i.size} for i in job.inputs],
        "outputs": outputs,
    }
