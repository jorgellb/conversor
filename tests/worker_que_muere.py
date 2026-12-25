"""Worker de Celery para tests/test_muertes.py: a su proceso lo matan a mitad del trabajo, como hace el núcleo sin memoria."""
import os
import signal
import time
from pathlib import Path

from core import memory
from core.celeryapp import celery_app  # noqa: F401 - la aplicación que arranca `celery -A`
from tools import tasks

memory.EVENTS = (Path(os.environ["MUERTE_EVENTOS"]),)


def _die(job_id, attempt, sealed=""):
    if job_id.startswith("lento"):
        signal.signal(signal.SIGUSR1, signal.SIG_IGN)  # como un motor nativo que no atiende al aviso de tiempo agotado
        time.sleep(60)
    os.kill(os.getpid(), signal.SIGKILL)


tasks.execute = _die
