"""Límites por plan (9.3). La fuente de verdad en producción es la tabla `plans`."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from core.errors import ErrorCode

# Límites que el pase sube (D-426): el detalle del error («clave:necesita>máximo») y el campo del plan que hay detrás.
RAISED = {"pdf_pages": "pdf_pages", "audio_minutes": "audio_minutes", "audio_length": "audio_minutes", "video_minutes": "video_minutes",
          "tts_chars": "tts_chars_task", "ai_pages": "ai_pages_task", "ai_task": "ai_requests_task", "ai_doc": "ai_requests_task",
          "ai_files": "ai_requests_task", "ai_span": "ai_requests_task", "upload_mb": "max_file_mb", "task_mb": "max_task_mb",
          "mesh_triangles_count": "mesh_triangles"}
# Los que no dicen cuánto haría falta, y los que solo existen con el pase.
WITH_PASS = frozenset({"video_plan", "dpi_plan", "mesh_triangles", "cad_triangles", "slides_video", "request_signers", "request_open"})
# Cuotas de la plataforma, iguales para todos.
SAME_FOR_ALL = frozenset({"seal_limit", "seal_account_limit", "request_limit"})


class PlanLimits(BaseModel):
    name: str
    # Identificador del plan (anon, free o pro): algunas opciones solo existen en Pro.
    id: str = ""
    light_tasks_day: int
    heavy_tasks_day: int
    files_per_task: int
    max_file_mb: int
    max_task_mb: int
    pdf_pages: int
    audio_minutes: int
    video: bool
    video_minutes: int
    mesh_triangles: int
    ai_requests_day: int
    ai_requests_task: int
    ai_pages_task: int
    tts_chars_task: int
    retention_hours: int
    priority: int

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024

    @property
    def max_task_bytes(self) -> int:
        return self.max_task_mb * 1024 * 1024

    def tasks_for(self, cost_class: str) -> int:
        return self.heavy_tasks_day if cost_class == "heavy" else self.light_tasks_day


def load_plans_file(path: Path) -> dict[str, PlanLimits]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return {pid: PlanLimits(**{**values, "id": pid}) for pid, values in data["plans"].items()}


@lru_cache(maxsize=4)
def _plans(path: Path) -> dict[str, PlanLimits]:
    return load_plans_file(path)


def pass_helps(code: str, detail: str | None, plans_file: Path) -> bool:
    """Si con el pase de 24 horas esto habría salido: solo entonces se ofrece (D-426). Un límite de la herramienta (25 MB de
    datos, 100 megapíxeles), uno de la plataforma o un archivo que tampoco cabe con el pase no se arreglan pagando."""
    key, _, values = (detail or "").partition(":")
    if key in WITH_PASS:
        return True
    if code == ErrorCode.QUOTA_EXCEEDED:
        return key not in SAME_FOR_ALL
    if key not in RAISED:
        return False
    plans, field = _plans(plans_file), RAISED[key]
    need, _, top = values.partition(">")
    if not need.isdigit() or not top.isdigit():  # una duración como «1:05:20»
        return True
    others = {getattr(plan, field) for name, plan in plans.items() if name != "pro"}
    return int(top) in others and int(need) <= getattr(plans["pro"], field)


def effective_plan_id(profile) -> str:
    """Plan con el que trabaja una cuenta ahora (D-273): «pro» mientras dure un pase de 24 h pagado (o si un administrador
    se lo dio como plan base); si no, su plan base. Lo usan la API, los hooks de subida y los workers."""
    from datetime import datetime, timezone

    if profile is None:
        return "free"
    until = getattr(profile, "pass_until", None)
    if until is not None and until > datetime.now(timezone.utc):
        return "pro"
    return profile.plan_id
