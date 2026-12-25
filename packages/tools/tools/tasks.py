"""Tarea genérica de los workers: ejecuta una herramienta sobre un trabajo (5.3)."""
from __future__ import annotations

import errno
import logging
import os
import shutil
import signal
from datetime import date
import threading
import time
from contextlib import contextmanager, suppress
from pathlib import Path

import redis
from billiard.exceptions import SoftTimeLimitExceeded
from celery.exceptions import Reject, TimeLimitExceeded, WorkerLostError
from celery.signals import task_failure, worker_init, worker_process_init

from core import disk, queueguard, quotas
from core.celeryapp import celery_app
from core.db import OUTAGE, patiently, session_scope
from core.envguard import harden_process
from core.errors import AppError, ErrorCode, ToolError
from core.jobs import MAX_ATTEMPTS, MEMORY_ATTEMPTS, complete, fail, heartbeat, load_plan, requeue, start_attempt
from core.memory import oom_kills
from core.models import Job
from core.registry import load_impl, load_registry
from core.secretbox import open_sealed
from core.settings import get_settings
from core.storage import Store
from core.valkey import get_valkey
from tools.base import EngineMemory, Handoff, InputFile, ToolContext, describe_output, is_damaged_input, temporary_files_by
from tools.entradas import check_inputs, named_damage

log = logging.getLogger("worker")
HEARTBEAT_SECONDS = 30
PROGRESS_SECONDS = 3  # cada cuánto se guarda el progreso, si ha cambiado (D-427)
# Con menos sitio que esto en el almacén, un motor que falla falla por eso, aunque diga que el archivo está dañado.
DISK_FULL_BYTES = 64 * 1024 ** 2
OUTAGE_PAUSE = 5.0


@worker_process_init.connect
def _harden(**_kwargs) -> None:
    harden_process()


class TimeUp(BaseException):
    """Se acabó el tiempo del trabajo. No hereda de Exception a propósito: ver `deadline`."""


@contextmanager
def deadline():
    """Mientras dura, el aviso de tiempo agotado de Celery (SIGUSR1) llega como TimeUp. El suyo, SoftTimeLimitExceeded, es una
    Exception corriente, y cualquier «si falla, sigue sin esto» (de una herramienta, de Docling, de pyHanko…) se lo queda: el
    trabajo seguía con un resultado falso hasta que lo mataban, y mantenimiento lo repetía otras dos veces."""
    if threading.current_thread() is not threading.main_thread():  # solo el hilo principal recibe señales
        yield
        return

    def up(_signum, _frame):
        raise TimeUp

    before = signal.signal(signal.SIGUSR1, up)
    try:
        yield
    finally:
        signal.signal(signal.SIGUSR1, before)


class _Heartbeat(threading.Thread):
    def __init__(self, job_id: str):
        super().__init__(daemon=True)
        self.job_id = job_id
        self.stop_event = threading.Event()
        self.progress: float | None = None
        self.message: str | None = None
        self.news = False
        self.sent = time.monotonic()

    def tell(self, progress: float, message: str | None) -> None:
        """El progreso de la herramienta. No retrocede, aunque un motor empiece otra pasada."""
        progress = max(progress, self.progress or 0.0)
        self.news = self.news or message != self.message or round(progress, 2) != round(self.progress or 0.0, 2)
        self.progress, self.message = progress, message

    def run(self) -> None:
        while not self.stop_event.wait(PROGRESS_SECONDS):
            if self.news or time.monotonic() - self.sent >= HEARTBEAT_SECONDS:
                self.flush()

    def flush(self) -> None:
        self.news, self.sent = False, time.monotonic()
        try:
            with session_scope() as s:
                heartbeat(s, self.job_id, self.progress, self.message)
        except Exception:  # noqa: BLE001 - un latido fallido no debe tumbar el trabajo
            log.warning("latido fallido", extra={"job_id": self.job_id})


def execute(job_id: str, attempt: int, sealed: str = "") -> str:
    """Lógica del trabajo, separada de Celery para poder probarla de forma síncrona."""
    settings = get_settings()
    r = get_valkey()
    registry = load_registry()
    with session_scope() as s:
        if not start_attempt(s, job_id, attempt):
            return "descartado"
        job = s.get(Job, job_id)
        spec = registry.require(job.tool)
        plan = load_plan(s, "anon" if job.owner_type == "anon" else _plan_of(s, job), settings)
        inputs = [InputFile(Path(i.path), i.name, i.ext, i.size, i.sha256) for i in job.inputs]
        options = spec.options.model_validate(job.options)
        queue = job.queue
        locale = job.locale or "es"
        owner = (job.owner_type, job.owner_id)
        stage = job.stage
        expires_at = job.expires_at
        ai_state = (job.ai_reserved or 0, job.ai_used or 0, job.created_at)
        priority = job.priority
    _tally(queueguard.on_start, r, queue)
    store = Store(settings.FILESTORE_PATH)
    if attempt > 1:
        # Un intento que murió a medias deja sus restos: ocupan sitio y un resultado a medias le quita el nombre al bueno.
        shutil.rmtree(store.work_dir(job_id), ignore_errors=True)
        if stage is None:
            shutil.rmtree(store.out_dir(job_id), ignore_errors=True)
    store.ensure_job_dirs(job_id)
    # Cada intento, en su carpeta: uno al que se dio por muerto puede seguir vivo, y al acabar borraba la del siguiente.
    work = store.work_dir(job_id) / str(attempt)
    work.mkdir(exist_ok=True)
    hb = _Heartbeat(job_id)

    def charge(cost_class: str) -> None:
        """Tarea extra para el dueño cuando la herramienta descubre que hace un trabajo más caro (A.9)."""
        try:
            with session_scope() as s:
                quotas.count_task(s, [owner], plan, cost_class)
        except AppError as exc:
            raise ToolError(ErrorCode.QUOTA_EXCEEDED, f"sin tareas {cost_class}") from exc

    ctx = ToolContext(
        job_id=job_id, tool=spec.slug_es, inputs=inputs, work=work, out=store.out_dir(job_id),
        options=options, secrets=open_sealed(settings.JOB_SECRETS_KEY, sealed) if sealed else {},
        plan=plan, settings=settings, store=store, threads=int(os.environ.get("THREADS", settings.THREADS)), locale=locale,
        report=hb.tell, charge=charge, owner=owner, expires_at=expires_at, stage=stage, home_queue=spec.queue,
    )
    ai_budget = None
    if spec.ai is not None and spec.ai.used_by(options.model_dump()):
        ai_budget, ctx.ai = _ai_client(settings, r, spec, owner, plan, job_id, ai_state)

    def again() -> str:
        """Otro intento, dentro de un rato. El sobre cifrado viaja igual que en el primer envío: nunca hay secretos en claro en
        Valkey."""
        if not patiently(lambda s: requeue(s, job_id, attempt)):
            return "descartado"
        celery_app.send_task("tools.tasks.run_job", args=[job_id, attempt + 1, sealed], queue=queue,
                             countdown=10 * attempt, soft_time_limit=spec.time_limit, time_limit=spec.time_limit + 60)
        _tally(queueguard.on_enqueue, r, queue)
        return "reintento"

    started = time.monotonic()
    result = "ok"
    hb.start()  # nada entre esto y el `finally` que lo para: un latido suelto haría pasar por vivo a un trabajo muerto
    try:
        with deadline(), temporary_files_by(work):
            if stage is None:
                check_inputs(ctx)  # vacíos, cortados o sin páginas, con su nombre, antes de gastar un motor (D-351)
            outputs = load_impl(spec)(ctx)
            if any(i.ext == "pdf" for i in inputs) and any(str(o["path"]).lower().endswith(".pdf") for o in outputs):
                from tools.pdf.common import with_signature_notes

                outputs = with_signature_notes(ctx, outputs)
        # Solo chat-pdf acaba sin archivos; en las demás, un «terminado» sin nada que descargar es un archivo sin contenido.
        if not outputs and spec.ai is None:
            raise ToolError(ErrorCode.CORRUPT_FILE, "sin resultado")
        described = [describe_output(Path(o["path"]), o.get("name"), o.get("note")) for o in outputs]
        if not patiently(lambda s: complete(s, job_id, attempt, described)):
            result = "descartado"
    except Handoff as step:
        # Sigue en otra cola con un intento nuevo: el intento no se pierde por cambiar de etapa.
        moved = patiently(lambda s: requeue(s, job_id, attempt, attempts=0, queue=step.queue, worker_group=step.group,
                                            stage=step.stage, message=step.message))
        if moved:
            celery_app.send_task("tools.tasks.run_job", args=[job_id, 1, sealed if step.keep_secrets else ""], queue=step.queue,
                                 priority=priority,
                                 soft_time_limit=spec.time_limit, time_limit=spec.time_limit + 60)
            _tally(queueguard.on_enqueue, r, step.queue)
        result = "etapa" if moved else "descartado"
    except (TimeUp, SoftTimeLimitExceeded):
        patiently(lambda s: fail(s, job_id, attempt, ErrorCode.TIMEOUT))
        result = "timeout"
    except ToolError as exc:
        full = exc.code in (ErrorCode.CORRUPT_FILE, ErrorCode.ENGINE_FAILED, ErrorCode.INTERNAL) and _disk_full(exc, store.root, job_id)
        code = ErrorCode.DISK_FULL if full else exc.code
        no_memory = exc.code == ErrorCode.LIMIT_EXCEEDED and exc.detail == "memory" and not isinstance(exc, EngineMemory)
        if (exc.transient or full) and attempt < MAX_ATTEMPTS or no_memory and attempt < MEMORY_ATTEMPTS:
            result = again()
        else:
            text = None if full else named_damage(code, exc.detail, inputs, exc.path)
            patiently(lambda s: fail(s, job_id, attempt, code, text))
            result = code
    except MemoryError:
        patiently(lambda s: fail(s, job_id, attempt, ErrorCode.LIMIT_EXCEEDED, "memory"))
        log.exception("sin memoria", extra={"job_id": job_id, "tool": spec.slug_es})
        result = ErrorCode.LIMIT_EXCEEDED
    except Exception as exc:  # noqa: BLE001
        full = _disk_full(exc, store.root, job_id)
        if (full or isinstance(exc, (*OUTAGE, redis.RedisError))) and attempt < MAX_ATTEMPTS:
            result = again()
            return result
        # Un archivo roto que la herramienta no esperaba: la persona lo sabe y la traza queda en el registro (D-282).
        code = ErrorCode.DISK_FULL if full else ErrorCode.CORRUPT_FILE if is_damaged_input(exc) else ErrorCode.INTERNAL
        text = named_damage(code, None, inputs) if code == ErrorCode.CORRUPT_FILE else None
        ours = patiently(lambda s: fail(s, job_id, attempt, code, text))
        if ours:
            log.exception("archivo dañado" if code == ErrorCode.CORRUPT_FILE else "fallo inesperado", extra={"job_id": job_id, "tool": spec.slug_es})
        else:
            # Cancelado o caducado a mitad: le han borrado la carpeta, no es un fallo de la herramienta.
            log.info("trabajo abandonado", extra={"job_id": job_id, "tool": spec.slug_es})
        result = "error" if ours else "descartado"
    finally:
        hb.stop_event.set()
        shutil.rmtree(work, ignore_errors=True)
        with suppress(OSError):  # si otro intento está dentro, no está vacía
            work.parent.rmdir()
        if result == "descartado" and _abandoned(job_id):
            store.remove_job(job_id)
        if result != "etapa":
            _tally(disk.release, r, f"job:{job_id}")
        if ai_budget is not None and result not in ("etapa", "reintento"):
            try:
                ai_budget.settle()
            except Exception:  # noqa: BLE001 - devolver la reserva no debe tapar el resultado
                log.exception("no se ha podido devolver la reserva de IA", extra={"job_id": job_id})
        _tally(queueguard.on_finish, r, queue, time.monotonic() - started)
    return result


def _tally(action, *args) -> None:
    """Contadores y reservas de Valkey: si no responde, mantenimiento los corrige. El trabajo no depende de ellos."""
    try:
        action(*args)
    except redis.RedisError as exc:
        log.warning("Valkey no responde", extra={"error": type(exc).__name__})


def _disk_full(exc: BaseException, root: Path, job_id: str) -> bool:
    """No es el archivo de la persona ni un fallo de la herramienta: no queda sitio, y puede que dentro de un rato sí."""
    free = shutil.disk_usage(root).free
    cause: BaseException | None = exc
    full = free < DISK_FULL_BYTES
    while cause is not None and not full:
        full = isinstance(cause, OSError) and cause.errno in (errno.ENOSPC, errno.EDQUOT)
        cause = cause.__cause__ or cause.__context__
    if full:
        log.error("sin espacio en disco", extra={"job_id": job_id, "free_mb": free // 1024 ** 2, "error": type(exc).__name__})
    return full


def _ai_client(settings, r, spec, owner, plan, job_id: str, state):
    """Presupuesto del trabajo y cliente de IA (6.3): sigue la reserva hecha al encolar."""
    from core.ai.budget import budget_day
    from core.ai.client import AIClient, JobBudget

    reserved, used, created = state
    day = budget_day(settings, created) if created else None
    budget = JobBudget(settings=settings, r=r, owner_type=owner[0], owner_id=owner[1], plan=plan, reserved=reserved,
                       used=used, job_id=job_id, day=date.fromisoformat(day) if day else None)
    return budget, AIClient(settings=settings, r=r, tool=spec.slug_es, category=spec.category, budget=budget)


def _abandoned(job_id: str) -> bool:
    """Cancelado, caducado o borrado: nadie quiere ya sus archivos. Si lo lleva otro intento, la carpeta es suya."""
    with session_scope() as s:
        status = s.query(Job.status).filter(Job.id == job_id).scalar()
    return status in (None, "cancelled", "expired")


def _plan_of(session, job: Job) -> str:
    from core.models import Profile

    from core.plans import effective_plan_id

    # Se aceptó con el pase activo: vale aunque acabe mientras espera o entre etapas (D-277).
    if job.plan_id == "pro":
        return "pro"
    return effective_plan_id(session.get(Profile, job.owner_id))


@celery_app.task(name="tools.tasks.run_job", acks_late=True)
def run_job(job_id: str, attempt: int, sealed: str = "") -> str:
    try:
        return execute(job_id, attempt, sealed)
    except OUTAGE as exc:
        # El mensaje vuelve a la cola. Dado por hecho, se perdía, y en unos segundos de corte los workers vaciaban la cola
        # entera: todos esos trabajos esperaban 15 minutos a que mantenimiento los echara en falta. Si el corte llegó con el
        # trabajo ya empezado, el mensaje repetido se descarta solo (`start_attempt`).
        log.warning("base de datos caída: el trabajo vuelve a la cola", extra={"job_id": job_id})
        time.sleep(OUTAGE_PAUSE)
        raise Reject("base de datos caída", requeue=True) from exc


@task_failure.connect
def _tell_of_a_death(sender=None, exception=None, args=None, **_kwargs) -> None:
    """Ha muerto el proceso que llevaba un trabajo, y él ya no puede decirlo: lo cuenta el principal, que es donde Celery lanza
    esta señal con esos dos errores (D-425). Aquí no se toca la base de datos: los procesos hijos heredarían su conexión."""
    if getattr(sender, "name", "") != "tools.tasks.run_job" or not isinstance(exception, (WorkerLostError, TimeLimitExceeded)):
        return
    job_id, attempt, sealed = (*args, "")[:3]
    # Nadie más manda SIGKILL a un hijo: `docker stop` avisa antes al principal, y el tiempo agotado llega con su propio error.
    no_memory = "SIGKILL" in str(exception) and oom_kills() > 0
    why = "timeout" if isinstance(exception, TimeLimitExceeded) else "memory" if no_memory else "lost"
    log.error("ha muerto el proceso de un trabajo", extra={"job_id": job_id, "why": why, "error": str(exception)[:200]})
    celery_app.send_task("core.maintenance.job_died", args=[job_id, attempt, why, sealed], queue="maintenance")


@worker_init.connect
def _check_secrets(**_kwargs) -> None:
    """Matriz de secretos (12.1): un worker que ve variables que no le tocan no arranca."""
    import sys

    from core.envguard import violations

    role = os.environ.get("SERVICE_ROLE", "")
    extra = violations(role) if role else []
    if extra and os.environ.get("APP_ENV", "production") != "development":
        log.critical("variables no permitidas en %s: %s", role, ", ".join(extra))
        sys.exit(78)
