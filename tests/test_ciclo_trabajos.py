"""Ciclo de vida de los trabajos, borrado de cuenta y conservación (D-277)."""
from __future__ import annotations

import time
import uuid
from datetime import timedelta

import pikepdf
import pytest
from sqlalchemy import select


@pytest.fixture()
def queued(api, tus_upload, user_token, tmp_path, monkeypatch):
    """Crea trabajos sin ejecutarlos: se quedan en cola."""
    from app.routers import jobs
    from core import queueguard
    from core.valkey import get_valkey

    monkeypatch.setitem(jobs.ENQUEUE, "fn", lambda job, sealed, spec: queueguard.on_enqueue(get_valkey(), job.queue))

    def make(token, tool="comprimir-pdf", options=None, path=None):
        if path is None:
            path = tmp_path / f"{uuid.uuid4().hex}.pdf"
            doc = pikepdf.new()
            doc.add_blank_page(page_size=(200, 200))
            doc.docinfo["/Title"] = uuid.uuid4().hex
            doc.save(path)
        upload, _ = tus_upload(token, tool, path)
        res = api.post("/v1/jobs", json={"tool": tool, "upload_ids": [upload], "options": options or {}},
                       headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 201, res.text
        return res.json()["id"], path

    return make


def test_another_password_is_another_job(queued, user_token):
    token = user_token()
    first, path = queued(token, "proteger-pdf", {"contrasena_apertura": "primera-123"})
    second, _ = queued(token, "proteger-pdf", {"contrasena_apertura": "segunda-456"}, path)
    again, _ = queued(token, "proteger-pdf", {"contrasena_apertura": "segunda-456"}, path)
    assert first != second and again == second


def test_cancelled_job_stays_cancelled_and_frees_the_queue(api, queued, user_token):
    from core.db import session_scope
    from core.jobs import complete, fail, requeue, start_attempt
    from core.models import Job, JobOutput
    from core.valkey import get_valkey

    token, r = user_token(), get_valkey()
    headers = {"Authorization": f"Bearer {token}"}
    before = int(r.get("q:pdf:pending") or 0)
    job, _ = queued(token)
    assert api.delete(f"/v1/jobs/{job}", headers=headers).status_code == 200
    assert int(r.get("q:pdf:pending") or 0) == before

    running, _ = queued(token)
    with session_scope() as s:
        assert start_attempt(s, running, 1)
    api.delete(f"/v1/jobs/{running}", headers=headers)
    with session_scope() as s:
        out = {"name": "a.pdf", "path": "/x/a.pdf", "size": 1, "mime": "application/pdf", "sha256": ""}
        assert not complete(s, running, 1, [out])
        assert not fail(s, running, 1, "INTERNAL")
        assert not requeue(s, running, 1)
        assert s.get(Job, running).status == "cancelled"
        assert not s.scalars(select(JobOutput).where(JobOutput.job_id == running)).all()


def test_expired_job_keeps_only_metadata(queued, user_token):
    from core.db import session_scope
    from core.jobs import utcnow
    from core.maintenance import cleanup_expired
    from core.models import Job

    job, _ = queued(user_token())
    with session_scope() as s:
        s.get(Job, job).expires_at = utcnow() - timedelta(minutes=1)
    cleanup_expired()
    with session_scope() as s:
        row = s.get(Job, job)
        assert row.status == "expired" and row.options == {}
        assert [(i.name, i.path) for i in row.inputs] == [("", "")] and row.inputs[0].size > 0


def test_lost_message_is_sent_again_once(queued, user_token, monkeypatch):
    from core import maintenance
    from core.db import session_scope
    from core.jobs import utcnow
    from core.models import Job

    job, _ = queued(user_token())
    with session_scope() as s:
        s.get(Job, job).created_at = utcnow() - timedelta(minutes=20)
    sent = []
    monkeypatch.setattr(maintenance.celery_app, "send_task", lambda name, args, **kw: sent.append(args[0]))
    maintenance.requeue_stale()
    maintenance.requeue_stale()
    assert sent.count(job) == 1


def test_delete_account_removes_uploads_and_jobs(api, queued, tus_upload, user_token):
    from core.db import session_scope
    from core.models import Job, Upload

    uid = f"u-{uuid.uuid4().hex[:8]}"
    token = user_token(uid)
    _, path = queued(token)
    upload, _ = tus_upload(token, "comprimir-pdf", path)
    assert api.delete("/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    with session_scope() as s:
        assert s.get(Upload, upload) is None
        assert not s.scalars(select(Job).where(Job.owner_id == uid)).all()


@pytest.mark.parametrize("age", [timedelta(hours=24, seconds=5), timedelta(days=6), None], ids=["24-h", "6-dias", "sin-auth_time"])
def test_delete_account_needs_a_recent_session(api, queued, user_token, age):
    """Better Auth no borra la cuenta con una sesión de más de 24 h (D-277), pero la API borraba los datos con cualquier JWT."""
    from core.db import session_scope
    from core.models import Job

    uid = f"u-{uuid.uuid4().hex[:8]}"
    queued(user_token(uid))
    old = {"Authorization": f"Bearer {user_token(uid, session_age=age)}"}
    res = api.delete("/v1/me", headers=old)
    assert res.status_code == 403 and res.json()["error"]["code"] == "REAUTH_REQUIRED"
    assert "24 horas" in res.json()["error"]["message"]
    assert "24 hours" in api.delete("/v1/me", headers={**old, "Accept-Language": "en"}).json()["error"]["message"]
    with session_scope() as s:
        assert s.scalars(select(Job).where(Job.owner_id == uid)).all()
    # Lo demás de la cuenta sigue funcionando con esa sesión, y al volver a entrar se puede borrar.
    assert api.get("/v1/me/export", headers=old).status_code == 200
    fresh = user_token(uid, session_age=timedelta(hours=23, minutes=59))
    assert api.delete("/v1/me", headers={"Authorization": f"Bearer {fresh}"}).status_code == 200


def test_repeated_upload_is_rejected(api, tus_upload, user_token, queued):
    token = user_token()
    _, path = queued(token)
    upload, _ = tus_upload(token, "comprimir-pdf", path)
    res = api.post("/v1/jobs", json={"tool": "comprimir-pdf", "upload_ids": [upload, upload]}, headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 400


def test_worker_tells_damaged_files_from_its_own_bugs_and_never_delivers_nothing(queued, user_token, monkeypatch):
    """D-282: lo que lanza un lector con un archivo roto no es un error interno, y «terminado» lleva siempre algo."""
    from core.db import session_scope
    from core.models import Job
    from tools import tasks

    def broken(ctx):
        raise pikepdf.PdfError("roto")

    def bug(ctx):
        raise KeyError("fallo nuestro")

    for impl, code in ((broken, "CORRUPT_FILE"), (bug, "INTERNAL"), (lambda ctx: [], "CORRUPT_FILE")):
        monkeypatch.setattr(tasks, "load_impl", lambda spec, impl=impl: impl)
        job, _ = queued(user_token())
        tasks.execute(job, 1)
        with session_scope() as s:
            row = s.get(Job, job)
            assert (row.status, row.error_code) == ("failed", code)


def test_a_job_out_of_time_stops_even_inside_a_catch_all(queued, user_token, monkeypatch):
    """El aviso de Celery es una Exception: un «si falla, sigue sin esto» se lo quedaba y el trabajo acababa «bien», o lo
    mataban un minuto después y se repetía entero otras dos veces."""
    import signal
    import threading

    from core.db import session_scope
    from core.models import Job
    from tools import tasks

    def stubborn(ctx):
        threading.Timer(0.3, signal.pthread_kill, (threading.main_thread().ident, signal.SIGUSR1)).start()
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                time.sleep(0.05)
            except Exception:  # noqa: BLE001 - lo que hacen las herramientas con lo que es una mejora
                pass
        return []

    before = signal.getsignal(signal.SIGUSR1)
    monkeypatch.setattr(tasks, "load_impl", lambda spec: stubborn)
    job, _ = queued(user_token())
    started = time.monotonic()
    assert tasks.execute(job, 1) == "timeout"
    assert time.monotonic() - started < 4
    assert signal.getsignal(signal.SIGUSR1) is before
    with session_scope() as s:
        row = s.get(Job, job)
        assert (row.status, row.error_code) == ("failed", "TIMEOUT")


# --- Caídas de la base de datos, de Valkey y del disco (D-369) ----------------------------------------------------------------


def _down():
    from sqlalchemy.exc import OperationalError

    return OperationalError("SELECT 1", {}, Exception("the database system is shutting down"))


def _row(job):
    from core.db import session_scope
    from core.models import Job

    with session_scope() as s:
        row = s.get(Job, job)
        s.expunge(row)
    return row


def _writes(ctx):
    """Una herramienta que escribe un temporal y un resultado."""
    (ctx.work / "a-medias.tmp").write_bytes(b"x")
    out = ctx.output("resultado.txt")
    out.write_text("bien")
    return [{"path": str(out), "name": "resultado.txt"}]


def test_temporary_files_live_in_the_job_folder(queued, user_token, monkeypatch):
    """Los de las librerías también: /tmp son 64 MB, y el OCR de un escaneo grande acababa en «no queda sitio» (D-424)."""
    import tempfile
    from pathlib import Path

    from tools import tasks

    seen, before = [], tempfile.gettempdir()

    def tool(ctx):
        seen.append(Path(tempfile.gettempdir()).is_relative_to(ctx.work.parent) and not any(ctx.work.iterdir()))
        return _writes(ctx)

    monkeypatch.setattr(tasks, "load_impl", lambda spec: tool)
    job, _ = queued(user_token())
    assert tasks.execute(job, 1) == "ok"
    assert seen == [True] and tempfile.gettempdir() == before


def test_database_down_puts_the_message_back_in_the_queue(monkeypatch):
    """Dado por hecho, el mensaje se perdía y los workers vaciaban la cola entera contra una base de datos caída."""
    from celery.exceptions import Reject

    from tools import tasks

    def down(*_a):
        raise _down()

    monkeypatch.setattr(tasks, "execute", down)
    monkeypatch.setattr(tasks, "OUTAGE_PAUSE", 0)
    with pytest.raises(Reject) as rejected:
        tasks.run_job("x", 1)
    assert rejected.value.requeue is True


def test_finished_work_survives_a_database_restart(queued, user_token, monkeypatch):
    """El trabajo estaba hecho: se guarda en cuanto la base de datos vuelve, sin repetirlo."""
    from core import db
    from tools import tasks

    job, _ = queued(user_token())
    calls = []
    real = tasks.complete

    def flaky(*args):
        calls.append(1)
        if len(calls) < 3:
            raise _down()
        return real(*args)

    monkeypatch.setattr(tasks, "load_impl", lambda spec: _writes)
    monkeypatch.setattr(tasks, "complete", flaky)
    monkeypatch.setattr(db.time, "sleep", lambda _s: None)
    assert tasks.execute(job, 1) == "ok"
    row = _row(job)
    assert (row.status, row.attempts, len(calls)) == ("succeeded", 1, 3)


def test_patience_with_the_database_has_an_end(monkeypatch):
    from sqlalchemy.exc import OperationalError

    from core import db

    def down(_s):
        raise _down()

    with pytest.raises(OperationalError):
        db.patiently(down, seconds=0)


def test_valkey_down_does_not_spoil_a_finished_job(queued, user_token, monkeypatch):
    import redis

    from tools import tasks

    def down(*_a):
        raise redis.ConnectionError("Valkey caído")

    job, _ = queued(user_token())
    monkeypatch.setattr(tasks, "load_impl", lambda spec: _writes)
    for where, name in ((tasks.disk, "release"), (tasks.queueguard, "on_start"), (tasks.queueguard, "on_finish")):
        monkeypatch.setattr(where, name, down)
    assert tasks.execute(job, 1) == "ok"
    assert _row(job).status == "succeeded"


def test_second_attempt_starts_clean_and_a_late_first_one_does_not_touch_it(queued, user_token, monkeypatch):
    from core.db import session_scope
    from core.models import Job
    from core.settings import get_settings
    from core.storage import Store
    from tools import tasks

    job, _ = queued(user_token())
    store = Store(get_settings().FILESTORE_PATH)
    store.ensure_job_dirs(job)
    (store.out_dir(job) / "resultado.txt").write_text("a med")  # lo que dejó el intento que murió
    (store.work_dir(job) / "1").mkdir()
    (store.work_dir(job) / "1" / "resto.tmp").write_bytes(b"x")
    with session_scope() as s:
        s.get(Job, job).attempts = 1
    seen = []

    def tool(ctx):
        seen.append((ctx.work.name, sorted(p.name for p in ctx.work.iterdir()), (ctx.work.parent / "1").exists()))
        return _writes(ctx)

    monkeypatch.setattr(tasks, "load_impl", lambda spec: tool)
    assert tasks.execute(job, 2) == "ok"
    assert seen == [("2", [], False)]
    assert [(p.name, p.read_text()) for p in store.out_dir(job).iterdir()] == [("resultado.txt", "bien")]
    assert not store.work_dir(job).exists()


@pytest.mark.parametrize("how", ["excepción", "motor"])
def test_a_full_disk_is_retried_and_never_blamed_on_the_file(queued, user_token, monkeypatch, how):
    import errno
    from collections import namedtuple

    from core.errors import ErrorCode, ToolError
    from tools import tasks

    def full(ctx):
        if how == "excepción":
            raise OSError(errno.ENOSPC, "No space left on device")
        raise ToolError(ErrorCode.CORRUPT_FILE, "qpdf: error al escribir")  # lo que entiende un motor externo

    sent = []
    monkeypatch.setattr(tasks, "load_impl", lambda spec: full)
    monkeypatch.setattr(tasks.celery_app, "send_task", lambda name, args, **kw: sent.append(args[1]))
    job, _ = queued(user_token())
    if how == "motor":
        usage = namedtuple("usage", "total used free")
        monkeypatch.setattr(tasks.shutil, "disk_usage", lambda _p: usage(100, 100, 0))
    assert tasks.execute(job, 1) == "reintento"
    assert _row(job).status == "queued"
    assert tasks.execute(job, 2) == "reintento"
    tasks.execute(job, 3)
    row = _row(job)
    assert (row.status, row.error_code, row.message, sent) == ("failed", "DISK_FULL", None, [2, 3])


def test_valkey_restart_resends_what_it_lost_right_away(queued, user_token, monkeypatch):
    """Con el mensaje perdido se esperaban 15 minutos, y dos horas si el trabajo llevaba contraseña."""
    import json

    from core import maintenance
    from core.db import session_scope
    from core.jobs import utcnow
    from core.models import Job
    from core.valkey import get_valkey

    r = get_valkey()
    sent = []
    monkeypatch.setattr(maintenance.celery_app, "send_task", lambda name, args, **kw: sent.append(args[0]))
    maintenance.requeue_stale()  # apunta qué servidor es
    lost, kept, secret, new = (queued(user_token())[0] for _ in range(4))
    with session_scope() as s:
        for job in (lost, kept, secret):
            s.get(Job, job).created_at = utcnow() - timedelta(minutes=1)
        s.get(Job, secret).has_secrets = True
    sent.clear()
    maintenance.requeue_stale()
    assert not {lost, kept, secret, new} & set(sent)  # sin reinicio, un minuto en cola es normal

    # Vuelve con otra identidad hace 30 segundos, y con uno solo de los tres mensajes en su copia a disco.
    info = {**r.info("server"), "run_id": "otro", "uptime_in_seconds": 30}
    monkeypatch.setattr(type(r), "info", lambda self, *_a: info)
    r.rpush("pdf:5", json.dumps({"headers": {"argsrepr": f"['{kept}', 1, '']"}}))
    try:
        maintenance.requeue_stale()
        maintenance.requeue_stale()
    finally:
        r.delete("pdf:5", maintenance.QUEUES_SERVER)
    assert [j for j in sent if j in {lost, kept, secret, new}] == [lost]
    assert (_row(secret).status, _row(secret).error_code) == ("failed", "WORKER_LOST")
    assert _row(kept).status == _row(new).status == "queued"


def test_reservations_of_finished_jobs_are_released(queued, user_token):
    from core import disk, maintenance
    from core.valkey import get_valkey

    r = get_valkey()
    job, _ = queued(user_token())
    gone = f"job:{uuid.uuid4()}"
    r.hset(disk.RESERVATIONS_KEY, mapping={f"job:{job}": 10, gone: 20, "subida-perdida": 30})
    maintenance.cleanup_expired()
    assert r.hmget(disk.RESERVATIONS_KEY, f"job:{job}", gone, "subida-perdida") == ["10", None, None]


def test_a_disk_alert_that_was_not_sent_is_tried_again(services, monkeypatch):
    from core import maintenance
    from core.valkey import get_valkey

    calls = []

    def mail(*args):
        calls.append(args)
        if len(calls) == 1:
            raise OSError("SMTP caído")

    get_valkey().delete("alert:disk")
    monkeypatch.setattr(maintenance, "send_mail", mail)
    monkeypatch.setattr(maintenance.disk, "status", lambda *_a: maintenance.disk.DiskStatus(100, 99, 1, 0, 99.0, True))
    with pytest.raises(OSError):
        maintenance.disk_alert()
    maintenance.disk_alert()
    maintenance.disk_alert()
    get_valkey().delete("alert:disk")
    assert len(calls) == 2


def test_a_job_that_dies_while_starting_leaves_no_heartbeat(queued, user_token, monkeypatch):
    """Con el latido en marcha, mantenimiento lo daba por vivo para siempre."""
    import threading

    from tools import tasks

    def broken(*_a, **_kw):
        raise RuntimeError("fallo al preparar el trabajo")

    job, _ = queued(user_token())
    monkeypatch.setattr(tasks, "ToolContext", broken)
    with pytest.raises(RuntimeError):
        tasks.execute(job, 1)
    assert not [t for t in threading.enumerate() if isinstance(t, tasks._Heartbeat) and t.job_id == job]
