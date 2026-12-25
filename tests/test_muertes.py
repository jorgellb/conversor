"""Cuando muere el proceso que lleva un trabajo, se sabe enseguida y se dice por qué (D-425)."""
from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from core import memory
from core.errors import ErrorCode, ToolError
from test_ciclo_trabajos import _row, queued  # noqa: F401 - fixture compartida


def test_the_kernel_count_is_read_with_both_cgroup_versions(tmp_path, monkeypatch):
    new, old = tmp_path / "memory.events", tmp_path / "memory.oom_control"
    monkeypatch.setattr(memory, "EVENTS", (new, old))
    assert memory.oom_kills() == 0
    old.write_text("oom_kill_disable 0\nunder_oom 0\noom_kill 3\n")
    assert memory.oom_kills() == 3
    new.write_text("low 0\nhigh 0\nmax 41\noom 2\noom_kill 1\noom_group_kill 0\n")
    assert memory.oom_kills() == 1


def test_an_engine_killed_for_memory_says_so(tmp_path, monkeypatch):
    from tools.base import run_engine

    events = tmp_path / "memory.events"
    events.write_text("oom_kill 4\n")
    monkeypatch.setattr(memory, "EVENTS", (events,))
    with pytest.raises(ToolError) as other:  # las muertes de antes no son suyas
        run_engine(["sh", "-c", "kill -9 $$"], cwd=tmp_path, timeout=10)
    assert other.value.code == ErrorCode.ENGINE_FAILED
    with pytest.raises(ToolError) as mine:
        run_engine(["sh", "-c", f"echo oom_kill 5 > {events}; kill -9 $$"], cwd=tmp_path, timeout=10)
    assert (mine.value.code, mine.value.detail) == (ErrorCode.LIMIT_EXCEEDED, "memory")


@pytest.fixture
def running(queued, user_token):  # noqa: F811
    """Un trabajo en marcha, con restos de su intento en el almacén."""
    from core.db import session_scope
    from core.jobs import start_attempt
    from core.settings import get_settings
    from core.storage import Store

    def make(attempt=1, **options):
        job, _ = queued(user_token(), **options)
        with session_scope() as s:
            for n in range(1, attempt + 1):
                assert start_attempt(s, job, n)
        store = Store(get_settings().FILESTORE_PATH)
        store.ensure_job_dirs(job)
        (store.work_dir(job) / str(attempt)).mkdir()
        (store.work_dir(job) / str(attempt) / "resto.tmp").write_bytes(b"x")
        return job, store.work_dir(job)

    return make


@pytest.fixture
def sent(monkeypatch):
    from core import maintenance

    calls = []
    monkeypatch.setattr(maintenance.celery_app, "send_task", lambda name, args=None, **kw: calls.append((name, args, kw["queue"])))
    return calls


def test_a_file_that_does_not_fit_is_tried_twice_and_explained(running, sent):
    from core import maintenance
    from core.errors import message

    job, _ = running()
    assert maintenance.job_died(job, 1, "memory") == "reintento"
    assert sent == [("tools.tasks.run_job", [job, 2, ""], "pdf")] and _row(job).status == "queued"

    job, work = running(attempt=2)
    assert maintenance.job_died(job, 2, "memory") == "fallido"
    row = _row(job)
    assert (row.status, row.error_code, row.message) == ("failed", "LIMIT_EXCEEDED", "memory") and not work.exists()
    for lang, word in (("es", "memoria"), ("en", "memory")):
        assert word in message(row.error_code, lang, row.message)


def test_out_of_time_is_not_repeated_and_other_deaths_are(running, sent):
    from core import maintenance

    job, _ = running()
    assert maintenance.job_died(job, 1, "timeout") == "fallido" and _row(job).error_code == "TIMEOUT"
    job, _ = running(attempt=2)
    assert maintenance.job_died(job, 2, "lost") == "reintento"
    job, _ = running(attempt=3)
    assert maintenance.job_died(job, 3, "lost") == "fallido" and _row(job).error_code == "WORKER_LOST"
    assert len(sent) == 1


def test_a_late_notice_changes_nothing(running, sent):
    from core import maintenance

    job, work = running(attempt=2)
    assert maintenance.job_died(job, 1, "memory") == "descartado"
    assert _row(job).status == "running" and work.exists() and not sent


def test_the_password_travels_with_the_retry(running, sent):
    from core import maintenance

    options = {"tool": "proteger-pdf", "options": {"contrasena_apertura": "secreta-123"}}
    job, _ = running(**options)
    assert maintenance.job_died(job, 1, "memory", "sobre-cifrado") == "reintento"
    assert sent[0][1] == [job, 2, "sobre-cifrado"]
    job, _ = running(**options)
    assert maintenance.job_died(job, 1, "lost") == "fallido"  # sin el sobre no se puede repetir


@pytest.mark.parametrize("said", [
    "terminate called after throwing an instance of 'St9bad_alloc'",  # LibreOffice, Tesseract
    "Error code: 1 (OUT_OF_MEMORY: Out of memory allocating objects)",  # cwebp
    "Terminating thread with return code -12 (Cannot allocate memory)",  # FFmpeg
    "os::commit_memory failed; error='Not enough space' (errno=12)", "java.lang.OutOfMemoryError: Java heap space",  # veraPDF
    "MemoryError"])  # Calibre y los procesos de Python aparte
def test_an_engine_at_its_own_cap_is_not_a_damaged_file(tmp_path, said):
    from tools.base import EngineMemory, reading_input, run_engine

    (tmp_path / "dice.txt").write_text(f"Leyendo…\n{said}\n", encoding="utf-8")
    with pytest.raises(EngineMemory) as err, reading_input(1):  # el código 1 de estos motores suele ser un archivo dañado
        run_engine(["sh", "-c", "cat dice.txt >&2; exit 1"], cwd=tmp_path, timeout=10)
    assert (err.value.code, err.value.detail) == (ErrorCode.LIMIT_EXCEEDED, "memory")
    run_engine(["sh", "-c", "cat dice.txt >&2"], cwd=tmp_path, timeout=10)  # si ha terminado bien, da igual lo que diga


@pytest.mark.parametrize("said", ["moov atom not found", "No space left on device", "Too many open files", "memory.docx: not found"])
def test_other_failures_are_not_blamed_on_memory(tmp_path, said):
    from tools.base import EngineMemory, run_engine

    (tmp_path / "dice.txt").write_text(said, encoding="utf-8")
    with pytest.raises(ToolError) as err:
        run_engine(["sh", "-c", "cat dice.txt >&2; exit 1"], cwd=tmp_path, timeout=10)
    assert err.value.code == ErrorCode.ENGINE_FAILED and not isinstance(err.value, EngineMemory)


@pytest.mark.parametrize("engine, args, cap", [("tesseract", ["grande.png", "stdout"], 400), ("cwebp", ["grande.png", "-o", "x.webp"], 700)])
def test_a_real_engine_at_its_cap(tmp_path, engine, args, cap):
    from PIL import Image

    from tools.base import SAFE_PATH, EngineMemory, run_engine

    if not shutil.which(engine, path=SAFE_PATH):
        pytest.skip(f"{engine} no instalado")
    Image.effect_noise((8000, 8000), 60).save(tmp_path / "grande.png", compress_level=1)
    with pytest.raises(EngineMemory):
        run_engine([engine, *args], cwd=tmp_path, timeout=120, mem_mb=cap)


def test_a_job_at_the_cap_of_its_engine_is_not_repeated(queued, user_token, monkeypatch):  # noqa: F811
    from tools import tasks
    from tools.base import EngineMemory

    def tool(_ctx):
        raise EngineMemory

    monkeypatch.setattr(tasks, "load_impl", lambda spec: tool)
    job, _ = queued(user_token())
    assert tasks.execute(job, 1) == "LIMIT_EXCEEDED"
    assert (_row(job).status, _row(job).error_code, _row(job).message) == ("failed", "LIMIT_EXCEEDED", "memory")


def test_python_out_of_memory_is_explained_too(queued, user_token, monkeypatch):  # noqa: F811
    from tools import tasks

    def tool(_ctx):
        raise MemoryError

    monkeypatch.setattr(tasks, "load_impl", lambda spec: tool)
    job, _ = queued(user_token())
    assert tasks.execute(job, 1) == "LIMIT_EXCEEDED"
    assert (_row(job).error_code, _row(job).message) == ("LIMIT_EXCEEDED", "memory")


def test_a_real_worker_tells_when_its_process_is_killed(api, tmp_path):
    """Con Celery de verdad: la señal, sus argumentos y el texto del error son cosa suya y pueden cambiar de una versión a otra."""
    from core.celeryapp import celery_app
    from core.valkey import get_valkey

    r, queue = get_valkey(), f"muerte-{uuid.uuid4().hex[:8]}"
    events = tmp_path / "memory.events"
    events.write_text("oom_kill 0\n")
    root = Path(__file__).parent
    env = {**os.environ, "MUERTE_EVENTOS": str(events), "APP_ENV": "development",
           "PYTHONPATH": os.pathsep.join([str(root), *(p for p in sys.path if p)])}
    log = tmp_path / "celery.log"

    def notice(job_id: str) -> list:
        """El aviso que espera en la cola de mantenimiento."""
        until = time.monotonic() + 40
        while time.monotonic() < until:
            for raw in r.lrange("maintenance", 0, -1):
                args = json.loads(base64.b64decode(json.loads(raw)["body"]))[0]
                if args and args[0] == job_id:
                    r.lrem("maintenance", 1, raw)
                    return args
            time.sleep(0.2)
        pytest.fail(log.read_text()[-3000:])

    with log.open("wb") as out:
        worker = subprocess.Popen([sys.executable, "-m", "celery", "-A", "worker_que_muere", "worker", "-Q", queue, "-c", "1", "-n", f"{queue}@%h",
                                   "--without-gossip", "--without-mingle", "--prefetch-multiplier", "1"], cwd=root, env=env, stdout=out, stderr=out)
        try:
            def run(job_id, *args, **limits):
                with celery_app.connection(os.environ["VALKEY_URL"]) as broker:  # la aplicación pudo crearse antes que el servicio
                    celery_app.send_task("tools.tasks.run_job", args=[job_id, *args], queue=queue, connection=broker, **limits)
                return notice(job_id)

            assert run("cualquiera", 1, "sobre") == ["cualquiera", 1, "lost", "sobre"]
            events.write_text("oom_kill 1\n")
            assert run("grande", 2, "") == ["grande", 2, "memory", ""]
            assert run("lento", 1, "", soft_time_limit=1, time_limit=2) == ["lento", 1, "timeout", ""]
        finally:
            worker.send_signal(signal.SIGTERM)
            try:
                worker.wait(15)
            except subprocess.TimeoutExpired:
                worker.kill()
            r.delete(queue)
