"""ocr-pdf avisa de las páginas escaneadas de lado o del revés: sin «Autorrotar páginas», su texto no tiene sentido (D-366)."""
from __future__ import annotations

import shutil

import pytest

from test_tools import make_ctx, run  # noqa: F401 - fixture compartida

pytest.importorskip("ocrmypdf")
pytestmark = [pytest.mark.needs_tesseract,
              pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract no instalado")]


@pytest.fixture
def scan(tmp_path, fixtures_dir):
    """Un PDF de escaneos: cada número es lo que está girada esa página; None, una página en blanco."""
    from PIL import Image

    def build(*turns):
        with Image.open(fixtures_dir / "ocr-documento.jpg") as img:
            text = img.convert("L")
        page = Image.new("L", (text.width, 3 * text.height), 255)  # con tres líneas, Tesseract no se atreve a decir nada
        for k in range(3):
            page.paste(text, (0, k * text.height))
        pages = [Image.new("L", page.size, 255) if t is None else page.rotate(t, expand=True) for t in turns]
        path = tmp_path / "escaneo.pdf"
        pages[0].save(path, save_all=True, append_images=pages[1:], resolution=200)
        return path

    return build


def _notes(make_ctx, path, options, locale="es"):
    ctx = make_ctx("ocr-pdf", [path], options)
    ctx.locale = locale
    return [o.get("note") for o in run("ocr-pdf", ctx)]


def test_rotated_pages_are_named(make_ctx, scan):
    [note] = _notes(make_ctx, scan(0, 90, None, 180), {})
    assert note == "Las páginas 2, 4 están giradas y su texto no se lee bien: repítelo con «Autorrotar páginas»."


def test_one_page_in_english_and_in_a_text_file(make_ctx, scan):
    [note] = _notes(make_ctx, scan(0, 270), {"salida": "txt"}, "en")
    assert note == "Page 2 is rotated and its text is not read well: run it again with “Auto-rotate pages”."


def test_autorotate_turns_the_pages_it_warns_about(make_ctx, scan):
    """OCRmyPDF pide una confianza de 14 para girar, y a una página normal no le llega: la dejaba de lado."""
    from pathlib import Path

    path = scan(0, 90, 180, 270)
    text = Path(run("ocr-pdf", make_ctx("ocr-pdf", [path], {"autorrotar": True, "salida": "txt"}))[0]["path"]).read_text(encoding="utf-8")
    assert text.count("Logroño") == 12


def test_nothing_to_say_when_upright_or_already_rotating(make_ctx, scan):
    assert _notes(make_ctx, scan(0, 0), {}) == [None]
    assert _notes(make_ctx, scan(0, 90), {"autorrotar": True}) == [None]
