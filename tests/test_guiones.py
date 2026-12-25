"""Palabras partidas con un guion al final del renglón en el texto que da PDFium (D-441)."""
from __future__ import annotations

import time
from pathlib import Path

import pikepdf
import pytest

from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from tools.pdf.guiones import join_hyphens, with_hyphens

LINES = ["El contrato detalla la infor-", "mación de la parte arrendataria y el", "análisis físico-", "químico del agua. Otra información", "y otro ensayo físico-químico posterior."]


def _pdf(path: Path, lines: list[str]) -> Path:
    with pikepdf.new() as pdf:
        pdf.add_blank_page(page_size=(400, 300))
        page = pdf.pages[0]
        page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F=pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica, Encoding=pikepdf.Name.WinAnsiEncoding))))
        shown = b" ".join(b"(" + line.encode("cp1252") + b") Tj T*" for line in lines)
        page.Contents = pdf.make_stream(b"BT /F 12 Tf 16 TL 40 250 Td " + shown + b" ET")
        pdf.save(path)
    return path


@pytest.mark.parametrize("text,expected", [
    ("la infor\ufffemación y la información", "la información y la información"),
    ("la infor\x02mación", "la información"),
    ("un ensayo físico\ufffequímico, como el físico-químico", "un ensayo físico-químico, como el físico-químico"),
    ("the English\ufffeto-German set, English-to-German", "the English-to-German set, English-to-German"),
    ("using sequence\ufffealigned nets; a sequence is aligned", "using sequence-aligned nets; a sequence is aligned"),
    ("debe con\ufffetener; con el fin de tener", "debe contener; con el fin de tener"),
    ("el año 2025\ufffe2026 y CO\ufffeVID, Castilla\ufffeLa Mancha", "el año 2025-2026 y COVID, Castilla-La Mancha"),
    ("una pala\ufffebra par\ufffeti\ufffeda", "una palabra partida"),
    ("una lista \ufffe suelta", "una lista - suelta"),
])
def test_el_guion_de_partir_se_quita_y_el_de_la_palabra_se_queda(text, expected):
    assert join_hyphens([text]) == [expected]


def test_un_texto_muy_largo_sin_espacios_no_se_atasca():
    text = "a" * 200_000 + " infor\ufffemación"
    start = time.perf_counter()
    assert join_hyphens([text])[0].endswith(" información")
    assert time.perf_counter() - start < 2


def test_lo_que_dice_otra_pagina_tambien_cuenta():
    assert join_hyphens(["un anti\ufffeaéreo", "el anti-aéreo"]) == ["un anti-aéreo", "el anti-aéreo"]
    assert with_hyphens("infor\ufffemación") == "infor-mación"
    pages = ["sin nada que unir"]
    assert join_hyphens(pages) is pages


def test_pdf_a_txt_sin_caracteres_ilegibles(make_ctx, tmp_path):
    src = _pdf(tmp_path / "partido.pdf", LINES)
    text = Path(run("pdf-a-txt", make_ctx("pdf-a-txt", [src]))[0]["path"]).read_text("utf-8-sig")
    assert "\ufffe" not in text and "la información de la parte" in text and "análisis físico-químico del agua" in text
    faithful = Path(run("pdf-a-txt", make_ctx("pdf-a-txt", [src], {"modo": "fiel"}))[0]["path"]).read_text("utf-8-sig")
    assert "infor-\n" in faithful and "\ufffe" not in faithful  # tal como se ve


def test_el_chat_y_los_resumenes_leen_las_palabras_enteras(make_ctx, tmp_path):
    from tools.ai import documento

    ctx = make_ctx("resumir-pdf", [_pdf(tmp_path / "partido.pdf", LINES)])
    assert "la información de la parte" in documento._extract(ctx, ctx.inputs[0])[0]
