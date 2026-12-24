"""Cada herramienta ofrece solo opciones que cumple (D-284)."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pikepdf
import pytest
from PIL import Image
from contexto import make_ctx, run  # noqa: F401  (fixture)

from core.errors import ToolError
from core.registry import load_registry

FAMILY_ONLY = {"hoja_una_pagina", "ajustar_ancho", "diapositivas_ocultas", "paginas_notas", "comentarios_margen"}
EXPECTED = {
    "word-a-pdf": {"comentarios_margen"}, "odt-a-pdf": {"comentarios_margen"}, "rtf-a-pdf": {"comentarios_margen"},
    "pages-a-pdf": {"comentarios_margen"}, "excel-a-pdf": {"hoja_una_pagina", "ajustar_ancho"}, "ods-a-pdf": {"hoja_una_pagina", "ajustar_ancho"},
    "numbers-a-pdf": {"hoja_una_pagina"}, "csv-a-pdf": {"hoja_una_pagina", "ajustar_ancho"}, "ppt-a-pdf": {"diapositivas_ocultas", "paginas_notas"},
    "odp-a-pdf": {"diapositivas_ocultas", "paginas_notas"}, "keynote-a-pdf": {"diapositivas_ocultas", "paginas_notas"},
    "odg-a-pdf": set(), "visio-a-pdf": set(), "publisher-a-pdf": set(), "pub-a-pdf": set(), "convertir-a-pdf": FAMILY_ONLY,
}


def _fields(tool: str) -> dict:
    return load_registry().require(tool).options.model_json_schema().get("properties", {})


def test_each_office_family_only_has_its_own_options():
    for tool, own in EXPECTED.items():
        assert FAMILY_ONLY & set(_fields(tool)) == own, tool
    for tool in ("musicxml-a-pdf", "midi-a-pdf"):
        assert _fields(tool) == {}, tool  # MuseScore no admite ninguna
    assert not {"calidad_imagenes", "campos_formulario", "contrasena"} & set(_fields("csv-a-pdf"))


def test_libreoffice_fields_work_for_every_family():
    from tools.office.office_a_pdf import lo_fields

    for tool in EXPECTED:
        fields = lo_fields(load_registry().require(tool).options(), None)
        assert fields["exportBookmarks"] == "true" and fields["quality"] == "90" and fields["exportHiddenSlides"] == "false", tool
    on = lo_fields(SimpleNamespace(formato="pdfa", diapositivas_ocultas=True, hoja_una_pagina=True), "clave")
    assert (on["exportHiddenSlides"], on["singlePageSheets"], on["pdfa"]) == ("true", "true", "PDF/A-2b")


def test_fixed_image_tools_have_no_fake_format_and_only_their_colours():
    colours = {"pdf-a-jpg": ["color", "gris", "cmyk"], "pdf-a-png": ["color", "gris", "bn"], "pdf-a-webp": ["color", "gris"]}
    for tool, expected in colours.items():
        props = _fields(tool)
        assert "formato" not in props and props["color"]["enum"] == expected, tool
        assert set(props["color"]["x-labels"]) == set(expected) and "x-show-if" not in props.get("calidad", {})
        assert ("calidad" in props) == (tool != "pdf-a-png")
    assert _fields("pdf-a-imagenes")["formato"]["enum"] == ["jpg", "png", "webp"]


def test_pdf_to_images_same_result_as_the_browser(make_ctx, fixtures_dir):
    src = fixtures_dir / "fotos.pdf"
    for tool, options, ext, mode in (("pdf-a-png", {"color": "bn", "dpi": 72}, "png", "1"), ("pdf-a-jpg", {"color": "gris", "dpi": 72}, "jpg", "L"),
                                     ("pdf-a-webp", {"dpi": 72}, "webp", "RGB"), ("pdf-a-imagenes", {"color": "bn", "dpi": 72}, "png", "1"),
                                     ("pdf-a-imagenes", {"color": "cmyk", "formato": "png", "dpi": 72}, "jpg", "CMYK")):
        out = Path(run(tool, make_ctx(tool, [src], options))[0]["path"])
        if out.suffix == ".zip":
            with zipfile.ZipFile(out) as zf:
                name = zf.namelist()[0]
                data = zf.read(name)
        else:
            name, data = out.name, out.read_bytes()
        assert name.endswith(f".{ext}"), (tool, options)
        assert Image.open(io.BytesIO(data)).mode == mode, (tool, options)


def test_ocr_metadata_with_emoji_does_not_break_the_job():
    from tools.ocr.ocr_pdf import metadata_text

    assert metadata_text("Informe 😀 de año\x00 «ñ»") == "Informe de año «ñ»"
    assert metadata_text("😀") == "" and metadata_text("") == ""


def test_impossible_dpi_says_what_to_change(make_ctx, tmp_path):
    img = tmp_path / "foto.jpg"
    Image.new("RGB", (200, 100), "red").save(img)
    with pytest.raises(ToolError) as err:
        run("imagenes-a-pdf", make_ctx("imagenes-a-pdf", [img], {"tamano_pagina": "segun_imagen", "dpi": 10000}))
    assert (err.value.code, err.value.detail) == ("INVALID_OPTIONS", "image_page_size")
    out = run("imagenes-a-pdf", make_ctx("imagenes-a-pdf", [img], {"tamano_pagina": "segun_imagen", "dpi": 100}))
    with pikepdf.open(out[0]["path"]) as pdf:
        assert float(pdf.pages[0].mediabox[2]) == pytest.approx(144, abs=1)


def test_convert_from_pdf_ignores_a_colour_the_chosen_format_does_not_have(make_ctx, fixtures_dir, monkeypatch):
    """El formulario de convertir-desde-pdf ofrece todos los colores y cada uno dice a qué formato se aplica (D-288)."""
    from tools.convert import hub

    seen = {}

    def fake(spec):
        def run_target(ctx):
            seen[spec.slug_es] = ctx.options.model_dump()
            return []
        return run_target

    monkeypatch.setattr(hub, "load_impl", fake)
    for fmt, color, kept in (("jpg", "bn", "color"), ("png", "cmyk", "color"), ("png", "bn", "bn"), ("jpg", "cmyk", "cmyk")):
        hub.run(make_ctx("convertir-desde-pdf", [fixtures_dir / "texto.pdf"], {"formato": fmt, "color": color, "dpi": 100}))
        assert seen[f"pdf-a-{fmt}"]["color"] == kept and seen[f"pdf-a-{fmt}"]["dpi"] == 100, (fmt, color)


def test_tesseract_slow_to_answer_is_retried(monkeypatch):
    import subprocess

    from tools.ocr import ocr_pdf

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 30)

    ocr_pdf.installed_languages.cache_clear()
    monkeypatch.setattr(ocr_pdf.shutil, "which", lambda _: "/usr/bin/tesseract")
    monkeypatch.setattr(ocr_pdf.subprocess, "run", slow)
    with pytest.raises(ToolError) as err:
        ocr_pdf.installed_languages()
    assert err.value.transient
    ocr_pdf.installed_languages.cache_clear()
