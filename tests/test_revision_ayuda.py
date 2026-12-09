"""Defectos de las herramientas encontrados al revisar sus textos de ayuda (2026-12-09)."""
from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

import pikepdf
import pytest

from core.errors import ToolError
from test_tools import make_ctx, run  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = "contraseña-1"


def _registry_json() -> dict:
    return {t["slug_es"]: t for t in json.loads((ROOT / "packages/registry/registry.json").read_text(encoding="utf-8"))["tools"]}


def _text_pdf(dst: Path, *pages: str) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(dst))
    for text in pages:
        c.drawString(72, 700, text)
        c.showPage()
    c.save()
    return dst


def _locked(src: Path, dst: Path) -> Path:
    with pikepdf.open(src) as pdf:
        pdf.save(dst, encryption=pikepdf.Encryption(user=PASSWORD, owner="dueño-2"))
    return dst


def _blank_pdf(dst: Path, pages: int = 1) -> Path:
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(595, 842))
    pdf.save(dst)
    return dst


# --- organizar-pdf: el orden admite rangos y lo que no se entiende es un error ------------------------------------------


def test_organize_order_accepts_ranges_and_rejects_the_rest():
    from core.jobs import validate_options
    from core.options import parse_page_order
    from core.registry import load_registry

    assert parse_page_order("3, 1-2, 6-4, 3") == [3, 1, 2, 6, 5, 4, 3]
    assert parse_page_order(" ") == []
    for bad in ("1-3, x", "1-", "-2", "0", "2-0", "1–3", "1-200000"):
        with pytest.raises(ValueError):
            parse_page_order(bad)
    spec = load_registry().require("organizar-pdf")
    assert validate_options(spec, {"orden": "1-3, 5"})[0]["orden"] == [1, 2, 3, 5]
    assert validate_options(spec, {"orden": [2, 1]})[0]["orden"] == [2, 1]
    with pytest.raises(Exception) as err:
        validate_options(spec, {"orden": "1-3, siete"})
    assert getattr(err.value, "code", None) == "INVALID_OPTIONS"
    # El esquema publicado sigue siendo una lista de números: los enlaces y la API no cambian.
    assert spec.to_public()["options_schema"]["properties"]["orden"]["items"]["type"] == "integer"


# --- pdf-a-excel, pdf-a-ods y pdf-a-txt: el aviso de las páginas escaneadas nombra la herramienta, no su slug -----------


@pytest.mark.parametrize("tool", ["pdf-a-excel", "pdf-a-ods"])
def test_faithful_sheet_names_the_ocr_tool(make_ctx, tmp_path, tool):
    src = _blank_pdf(tmp_path / "escaneado.pdf")
    note = run(tool, make_ctx(tool, [src], {"modo": "fiel"}))[0]["note"]
    assert "«OCR de PDF»" in note and "ocr-pdf" not in note
    ctx = dataclasses.replace(make_ctx(tool, [src], {"modo": "fiel"}), locale="en")
    note = run(tool, ctx)[0]["note"]
    assert "“OCR PDF”" in note and "ocr-pdf" not in note


def test_txt_without_ocr_names_the_ocr_tool(make_ctx, tmp_path):
    src = _blank_pdf(tmp_path / "escaneado.pdf")
    note = run("pdf-a-txt", make_ctx("pdf-a-txt", [src], {"ocr_si_no_hay_texto": False}))[0]["note"]
    assert "«OCR de PDF»" in note and "ocr-pdf" not in note
