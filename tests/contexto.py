"""Lo que comparten las pruebas de herramientas: el contexto de un trabajo y su ejecución. Va aparte de test_tools.py y sin
librerías de documentos para que las pruebas de cada grupo se puedan ejecutar dentro de su imagen (D-376)."""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from core.plans import load_plans_file
from core.registry import load_registry
from core.settings import get_settings
from core.storage import Store
from tools.base import InputFile, ToolContext, sha256_file, temporary_files_by


@pytest.fixture()
def make_ctx(tmp_path):
    settings = get_settings()

    def make(tool: str, files: list[Path], options: dict | None = None, secrets: dict | None = None, plan: str = "pro") -> ToolContext:
        spec = load_registry().require(tool)
        store = Store(tmp_path / "files")
        job_id = str(uuid.uuid4())
        store.ensure_job_dirs(job_id)
        inputs = []
        for f in files:
            dst = store.in_dir(job_id) / f.name
            shutil.copyfile(f, dst)
            inputs.append(InputFile(dst, f.name, f.suffix.lstrip(".").lower().replace("jpeg", "jpg"), dst.stat().st_size, sha256_file(dst)))
        return ToolContext(job_id=job_id, tool=spec.slug_es, inputs=inputs, work=store.work_dir(job_id), out=store.out_dir(job_id),
                           options=spec.options.model_validate(options or {}), secrets=secrets or {},
                           plan=load_plans_file(settings.PLANS_FILE)[plan], settings=settings, store=store, threads=2)

    return make


def run(tool: str, ctx: ToolContext) -> list[dict]:
    from core.registry import load_impl

    with temporary_files_by(ctx.work):  # como en `tools.tasks.execute`
        return load_impl(load_registry().require(tool))(ctx)
