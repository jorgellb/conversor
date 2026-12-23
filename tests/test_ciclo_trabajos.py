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
