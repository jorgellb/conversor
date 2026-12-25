"""El pase se ofrece solo cuando con él la tarea habría salido (D-426)."""
from __future__ import annotations

import re

import pytest

from core.errors import DETAILS, message
from core.plans import RAISED, WITH_PASS, PlanLimits, pass_helps
from core.settings import Settings

PLANS = Settings().PLANS_FILE
# Hablan del plan, pero no salen de una tarea: el envío y el enlace del resultado tienen su propio aviso.
ELSEWHERE = {"share_hours", "mail_self_only"}


@pytest.mark.parametrize("code, detail", [
    ("LIMIT_EXCEEDED", "pdf_pages:450>300"), ("LIMIT_EXCEEDED", "pdf_pages:101>100"), ("LIMIT_EXCEEDED", "audio_length:45>30"),
    ("LIMIT_EXCEEDED", "audio_minutes:1:05:20>30"), ("LIMIT_EXCEEDED", "video_plan"), ("LIMIT_EXCEEDED", "mesh_triangles"),
    ("LIMIT_EXCEEDED", "dpi_plan"), ("FILE_TOO_LARGE", "upload_mb:300>100"), ("FILE_TOO_LARGE", "task_mb:301>300"),
    ("QUOTA_EXCEEDED", None), ("QUOTA_EXCEEDED", "sin tareas heavy"), ("QUOTA_EXCEEDED", "ai_day"),
])
def test_the_pass_raises_these(code, detail):
    assert pass_helps(code, detail, PLANS)


@pytest.mark.parametrize("code, detail", [
    ("LIMIT_EXCEEDED", None), ("LIMIT_EXCEEDED", "memory"), ("LIMIT_EXCEEDED", "file_mb:>25"), ("LIMIT_EXCEEDED", "image_pixels:120>100"),
    ("LIMIT_EXCEEDED", "Demasiados archivos en el ZIP"), ("LIMIT_EXCEEDED", "tool_pages:12>10"), ("TOO_MANY_FILES", "own_one_file"),
    ("LIMIT_EXCEEDED", "pdf_pages:3000>300"), ("FILE_TOO_LARGE", "upload_mb:1500>100"),  # tampoco caben con el pase
    ("LIMIT_EXCEEDED", "pdf_pages:2100>2000"), ("QUOTA_EXCEEDED", "seal_limit"), ("CORRUPT_FILE", "pdf_damaged:a.pdf"), ("INTERNAL", None),
])
def test_paying_would_not_help_with_these(code, detail):
    assert not pass_helps(code, detail, PLANS)


def test_every_text_that_blames_the_plan_offers_the_pass_and_no_other_does():
    fields = set(PlanLimits.model_fields)
    assert set(RAISED.values()) <= fields
    says = {k for k, v in DETAILS.items() if re.search(r"\b(?:tu|del|el) plan\b|\bpase\b", v["es"])} - ELSEWHERE
    assert says <= set(RAISED) | WITH_PASS
    assert "plan" not in message("LIMIT_EXCEEDED", "es") and "plan" not in message("LIMIT_EXCEEDED", "en")


def test_the_job_and_the_api_say_it(api, user_token, tus_upload, tmp_path):
    import pikepdf

    from core.db import session_scope
    from core.jobs import public_view
    from core.models import Job
    from core.registry import load_registry
    from core.settings import get_settings

    token = user_token()
    headers = {"Authorization": f"Bearer {token}"}
    path = tmp_path / "uno.pdf"
    doc = pikepdf.new()
    doc.add_blank_page(page_size=(200, 200))
    doc.save(path)
    upload, _ = tus_upload(token, "comprimir-pdf", path)
    job = api.post("/v1/jobs", json={"tool": "comprimir-pdf", "upload_ids": [upload], "options": {}}, headers=headers).json()["id"]
    with session_scope() as s:
        row = s.get(Job, job)
        for detail, offered in (("pdf_pages:450>300", True), ("memory", False)):
            row.status, row.error_code, row.message = "failed", "LIMIT_EXCEEDED", detail
            assert public_view(row, get_settings())["error"]["pass"] is offered
    many = api.post("/v1/jobs", json={"tool": "comprimir-pdf", "upload_ids": [f"u{n}" for n in range(21)], "options": {}}, headers=headers).json()
    assert (many["error"]["code"], many["error"]["pass"]) == ("TOO_MANY_FILES", True)
    # Con una herramienta de un solo archivo, el pase tampoco deja subir dos.
    single = next(t for t in load_registry().server_tools() if t.max_files == 1 and t.inputs and t.cost_class == "light" and not t.needs_video)
    options = {k: v for k, v in (("contrasena", "x"),) if k in single.secret_fields}
    one = api.post("/v1/jobs", json={"tool": single.slug_es, "upload_ids": ["a", "b"], "options": options}, headers=headers).json()
    assert (one["error"]["code"], one["error"]["pass"]) == ("TOO_MANY_FILES", False), single.slug_es
