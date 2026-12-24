"""Publisher a PDF (D-405): cada texto en su cuadro, repartido y sin tapar las fotos; y lo que LibreOffice da en blanco."""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import pytest

from contexto import make_ctx, run  # noqa: F401  (fixture)

etree = pytest.importorskip("lxml.etree")

from tools.office import publisher  # noqa: E402
from tools.office.publisher import DRAW, STYLE, SVG, TEXT, Box, arrange, holes_around, prepare_publisher  # noqa: E402

NS = " ".join(f'xmlns:{p}="urn:oasis:names:tc:opendocument:xmlns:{n}:1.0"' for p, n in (
    ("office", "office"), ("draw", "drawing"), ("svg", "svg-compatible"), ("text", "text"), ("style", "style"), ("fo", "xsl-fo-compatible")))
STORY = " ".join(f"palabra{n}" for n in range(220))


def _text(x: float, y: float, w: float, h: float, *paragraphs: str, style: str = "alto5") -> str:
    body = "".join(f'<text:p text:style-name="P"><text:span text:style-name="T">{p}</text:span></text:p>\n  ' for p in paragraphs)
    return (f'<draw:frame draw:style-name="{style}" svg:x="{x}cm" svg:y="{y}cm" svg:width="{w}cm" svg:height="{h}cm">\n '
            f'<draw:text-box>\n  {body}</draw:text-box>\n</draw:frame>')


def _photo(x: float, y: float, w: float, h: float) -> str:
    return (f'<draw:polygon draw:style-name="foto" svg:x="{x}cm" svg:y="{y}cm" svg:width="{w}cm" svg:height="{h}cm" '
            'svg:viewBox="0 0 10 10" draw:points="0,0 10,0 10,10 0,10"/>')


def _drawing(*pages: str) -> etree._Element:
    heights = "".join(f'<style:style style:name="alto{h}" style:family="graphic"><style:graphic-properties fo:min-height="{h}cm"/></style:style>'
                      for h in range(1, 13))
    return etree.fromstring(f'''<office:document {NS}><office:automatic-styles>{heights}
      <style:style style:name="medio" style:family="graphic">
        <style:graphic-properties fo:min-height="5.8cm" fo:padding-top="0.1cm" fo:padding-bottom="0.1cm" draw:textarea-vertical-align="middle"/></style:style>
      <style:style style:name="foto" style:family="graphic"><style:graphic-properties draw:fill="bitmap"/></style:style>
      <style:style style:name="P" style:family="paragraph"><style:paragraph-properties fo:line-height="100%"/></style:style>
      <style:style style:name="T" style:family="text"><style:text-properties fo:font-size="10pt" style:font-name="Arial"/></style:style>
      </office:automatic-styles><office:body><office:drawing>{"".join(f"<draw:page>{p}</draw:page>" for p in pages)}</office:drawing></office:body>
      </office:document>''')


def _frames(root) -> list[tuple[Box, str]]:
    return [(Box(*(float(f.get(SVG + n)[:-2]) for n in ("x", "y", "width", "height"))), " ".join(" ".join("".join(p.itertext()) for p in f.iter(TEXT + "p")).split()))
            for f in root.iter(DRAW + "frame")]


def test_a_story_goes_on_in_the_next_box_instead_of_starting_again():
    # Tres columnas enlazadas: LibreOffice pone el artículo entero en cada una y las estira hasta que cabe.
    root = _drawing("".join(_text(x, 2, 5, 25, "Primero " + STORY, "Último párrafo") for x in (8, 2, 14)))
    arrange(root)
    right, left, last = (_frames(root)[n] for n in (0, 1, 2))
    assert [box.h for box, _ in _frames(root)] == [5, 5, 5]
    assert left[1].startswith("Primero palabra0 ") and last[1].endswith("Último párrafo")
    assert " ".join(text for _, text in (left, right, last)).split() == f"Primero {STORY} Último párrafo".split()
    style = root.find(f".//{STYLE}style[@{STYLE}name='alto5']/{STYLE}graphic-properties")
    assert style.get(DRAW + "fit-to-size") == "shrink-to-fit" and style.get(DRAW + "auto-grow-height") == "false"


def test_formatting_survives_the_cut():
    root = _drawing(_text(2, 2, 5, 25, f"<text:a>enlace</text:a><text:tab/>{STORY}<text:s text:c=\"3\"/>fin") * 2)
    arrange(root)
    first, second = root.iter(DRAW + "frame")
    assert first.find(f".//{TEXT}a").text == "enlace" and first.find(f".//{TEXT}tab") is not None
    assert first.find(f".//{TEXT}tab").tail.startswith("palabra0") and second.find(f".//{TEXT}tab") is None
    assert second.find(f".//{TEXT}s") is not None and {s.get(TEXT + "style-name") for s in root.iter(TEXT + "span")} == {"T"}


def test_equal_cards_are_not_a_story():
    card = "Ana Núñez, fontanera. Calle Mayor 3, Teruel. Teléfono 978 000 000. Presupuestos sin compromiso."
    root = _drawing("".join(_text(2, y, 8, 5, card) for y in (1, 7, 13, 19)))
    arrange(root)
    assert [text for _, text in _frames(root)] == [card] * 4


def test_a_story_repeated_on_two_pages_stays_on_both():
    story = STORY[:1500].rsplit(" ", 1)[0]
    page = _text(2, 2, 6, 25, story, style="alto12") + _text(9, 2, 6, 25, story, style="alto12")
    root = _drawing(page, page)
    arrange(root)
    texts = [text for _, text in _frames(root)]
    assert texts[0] == texts[2] and texts[0].startswith("palabra0 ") and " ".join(texts[:2]).split() == story.split()


def test_a_stretched_box_gets_its_size_back():
    root = _drawing(_text(3, 10, 14, 10, "Título", style="medio"))
    arrange(root)
    assert _frames(root)[0][0] == Box(3, 12, 14, 6)


def test_text_goes_around_what_is_on_top_of_it():
    story = _text(2, 2, 8, 20, STORY, style="alto12")
    root = _drawing(story + _photo(2, 5, 4, 3) + _text(2, 8, 4, 1, "Pie de foto", style="alto1"))
    arrange(root)
    *pieces, caption = _frames(root)
    assert caption[1] == "Pie de foto" and " ".join(text for _, text in pieces).split() == STORY.split()
    assert [box for box, _ in pieces] == [Box(2, 2, 8, 3), Box(6, 5, 4, 4), Box(2, 9, 8, 5)]
    behind = _drawing(_photo(2, 5, 4, 3) + story)
    arrange(behind)
    assert [box for box, _ in _frames(behind)] == [Box(2, 2, 8, 12)]


def test_a_picture_that_covers_the_box_is_its_background():
    box = Box(2, 2, 8, 5)
    assert holes_around(box, [Box(1, 1, 20, 20)]) == [box]
    assert holes_around(box, []) == [box]


def test_page_numbers_and_the_empty_page_at_the_end():
    root = _drawing(_text(1, 1, 5, 1, "Página #", style="alto1"), _text(1, 1, 5, 1, "Ruta #7 del bus", style="alto1") + _text(1, 3, 5, 1, "#", style="alto1"), "")
    arrange(root)
    assert [text for _, text in _frames(root)] == ["Página 1", "Ruta #7 del bus", "2"]
    assert len(list(root.iter(DRAW + "page"))) == 2
    empty = _drawing("", "")
    arrange(empty)
    assert len(list(empty.iter(DRAW + "page"))) == 1


def test_a_hostile_drawing_does_not_take_minutes(monkeypatch):
    pages = "".join(_text(2, 2, 5, 25, "a " * 120_000) for _ in range(2)) + "".join(_photo(2, 2 + n / 1000, 3, 1) for n in range(3000))
    root = _drawing(pages)
    started = time.monotonic()
    arrange(root)
    assert time.monotonic() - started < 20
    monkeypatch.setattr(publisher, "MAX_FRAMES", 1)
    with pytest.raises(publisher.ToolError):
        arrange(_drawing(pages))


def test_external_entities_are_not_read(tmp_path):
    (tmp_path / "secreto").write_text("clave", encoding="utf-8")
    raw = etree.tostring(_drawing(_text(1, 1, 5, 1, "hola"))).decode()
    source = tmp_path / "a.fodg"
    source.write_text(f'<!DOCTYPE d [<!ENTITY x SYSTEM "file://{tmp_path}/secreto">]>' + raw.replace("hola", "hola &x;"), encoding="utf-8")
    assert "clave" not in re.sub(r"<!DOCTYPE.*?\]>", "", prepare_publisher(source, tmp_path / "b.fodg").read_text(encoding="utf-8"))


@pytest.fixture
def engines(monkeypatch):
    """LibreOffice del worker y Gotenberg, de mentira."""
    from tools.office import gotenberg, hojas

    fpdf = pytest.importorskip("fpdf")
    seen: dict = {"pages": ["texto"], "drawing": _drawing(_text(1, 1, 5, 9, "hola"))}

    def libreoffice(ctx, src: Path, target: str) -> Path:
        assert target == "fodg"
        if seen["drawing"] is None:
            raise publisher.ToolError(publisher.ErrorCode.ENGINE_FAILED, "soffice terminó con código 1")
        out = ctx.work / "dibujo.fodg"
        out.write_bytes(etree.tostring(seen["drawing"]))
        return out

    def convert(url, path, name, fields):
        seen["sent"] = (name, Path(path).read_bytes())
        pdf = fpdf.FPDF()
        for text in seen["pages"]:
            pdf.add_page()
            pdf.set_font("Helvetica", size=12)
            if text:
                pdf.cell(text=text)
        return bytes(pdf.output())

    monkeypatch.setattr(hojas, "libreoffice", libreoffice)
    monkeypatch.setattr(gotenberg, "libreoffice", convert)
    return seen


def test_gotenberg_gets_the_drawing_or_the_original_if_it_cannot_be_prepared(tmp_path, make_ctx, engines, caplog):
    source = tmp_path / "Boletín.pub"
    source.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600)
    out = run("publisher-a-pdf", make_ctx("publisher-a-pdf", [source]))
    assert out[0]["name"] == "Boletín.pdf" and engines["sent"][0] == "documento.fodg" and b"shrink-to-fit" in engines["sent"][1]
    engines["drawing"] = None
    with caplog.at_level(logging.WARNING):
        run("publisher-a-pdf", make_ctx("publisher-a-pdf", [source]))
    assert engines["sent"] == ("documento.pub", source.read_bytes())


def test_blank_pages_are_reported_and_a_blank_drawing_is_an_error(tmp_path, make_ctx, engines):
    source = tmp_path / "plano.vsd"
    source.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600)
    assert "página" not in run("visio-a-pdf", make_ctx("visio-a-pdf", [source]))[0]["note"]
    engines["pages"] = ["texto", "", "texto", ""]
    assert run("visio-a-pdf", make_ctx("visio-a-pdf", [source]))[0]["note"].endswith("ya estaba vacío: páginas 2, 4.")
    engines["pages"] = [""]
    with pytest.raises(publisher.ToolError) as error:
        run("visio-a-pdf", make_ctx("visio-a-pdf", [source]))
    assert error.value.detail == "nothing_drawn"
