"""Logs en JSON sin nombres de archivo ni contenido (12.4)."""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone


# Los únicos campos de `extra` que se escriben: ninguno lleva nombres de archivo, direcciones ni nada de las personas.
FIELDS = ("job_id", "tool", "sha256", "size", "duration_ms", "error_code", "queue", "request_id", "error", "why", "free_mb", "kind", "status")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in FIELDS:
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


SIGN_TOKEN_RE = re.compile(r"(/v1/sign/)[A-Za-z0-9_-]+")
# Búsquedas que llevan datos de personas en la consulta: nombres de archivo en el historial (`/v1/me/jobs?q=`) y correos
# en los pedidos del panel (`/v1/admin/billing/orders?q=`). El resto de la consulta (estado, página…) se queda.
SEARCH_RE = re.compile(r"([?&]q=)[^&\s\"]*")


def _redact(text: str) -> str:
    return SEARCH_RE.sub(r"\1***", SIGN_TOKEN_RE.sub(r"\1***", text))


class RedactSignTokens(logging.Filter):
    """Fuera de los logs de acceso: el token del firmante de solicitar-firmas, que va en la ruta (/v1/sign/{token}, 9.1),
    y lo que se busca con `q=` (12.4: los logs no llevan nombres de archivo ni correos)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(_redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.msg, str):
            record.msg = _redact(record.msg)
        return True


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # Celery registra los argumentos de las tareas en DEBUG; nunca deben salir en producción.
    logging.getLogger("celery.app.trace").setLevel(logging.WARNING)
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactSignTokens) for f in access.filters):
        access.addFilter(RedactSignTokens())
