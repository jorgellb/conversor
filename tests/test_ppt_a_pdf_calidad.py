"""PowerPoint a PDF (D-393): lo que se retoca de una presentación antes de dársela al LibreOffice de Gotenberg."""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest
from lxml import etree

pptx = pytest.importorskip("pptx")

from tools.office.preparar import MEDIUM_2, TABLE_STYLES, prepare_charts  # noqa: E402

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
ACCENT_1, ACCENT_3 = "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}", "{F5AB1C69-6EDB-4FF4-983F-18BD219EF322}"


def _deck(path: Path, *styles: str) -> Path:
    """Una presentación con una tabla por estilo, como la escribe python-pptx (y los asistentes que lo usan)."""
    deck = pptx.Presentation()
    for style in styles or (None,):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        if style is None:
            continue
        table = slide.shapes.add_table(3, 2, 0, 0, 4_000_000, 1_500_000).table
        table.cell(0, 0).text = "Zona"
        table._tbl.tblPr.find(f"{A}tableStyleId").text = style
    deck.save(path)
    return path


def _styles(path: Path) -> dict[str, etree._Element]:
    with zipfile.ZipFile(path) as zf:
        assert zf.testzip() is None
        return {el.get("styleId"): el for el in etree.fromstring(zf.read(TABLE_STYLES)).findall(f"{A}tblStyle")}


@pytest.mark.parametrize("locale", ["es", "en"])
def test_the_default_table_keeps_its_bold_header_and_total(tmp_path, locale):
    src = _deck(tmp_path / "a.pptx", ACCENT_1, ACCENT_3, ACCENT_1)
    assert _styles(src) == {}
    out = prepare_charts(src, tmp_path / "b.pptx", locale)
    found = _styles(out)
    assert set(found) == {ACCENT_1, ACCENT_3}
    for part in ("firstRow", "lastRow", "firstCol", "lastCol"):
        text = found[ACCENT_3].find(f"{A}{part}/{A}tcTxStyle")
        assert text.get("b") == "on" and text.find(f"{A}schemeClr").get("val") == "lt1"
        assert found[ACCENT_3].find(f"{A}{part}//{A}fill//{A}schemeClr").get("val") == "accent3"
    assert found[ACCENT_1].find(f"{A}wholeTbl/{A}tcTxStyle").get("b") is None
    assert len(pptx.Presentation(out).slides) == 3


def test_a_deck_with_its_own_definition_or_without_tables_is_left_alone(tmp_path):
    plain = _deck(tmp_path / "a.pptx")
    assert prepare_charts(plain, tmp_path / "b.pptx", "en") == plain
    once = prepare_charts(_deck(tmp_path / "c.pptx", ACCENT_1), tmp_path / "d.pptx", "en")
    assert prepare_charts(once, tmp_path / "e.pptx", "en") == once
    # Otro estilo («Sin estilo, cuadrícula de tabla») no se toca.
    other = _deck(tmp_path / "f.pptx", "{5940675A-B579-460E-94D1-54222C63F5DA}")
    assert prepare_charts(other, tmp_path / "g.pptx", "en") == other


def test_definitions_of_other_styles_stay(tmp_path):
    src, mixed = _deck(tmp_path / "a.pptx", ACCENT_1), tmp_path / "b.pptx"
    own = '<a:tblStyle styleId="{11111111-2222-3333-4444-555555555555}" styleName="De la empresa"/>'
    with zipfile.ZipFile(src) as zf, zipfile.ZipFile(mixed, "w") as out:
        for name in zf.namelist():
            data = zf.read(name)
            if name == TABLE_STYLES:
                data = re.sub(rb"/>\s*$", b">" + own.encode() + b"</a:tblStyleLst>", data)
            out.writestr(name, data)
    assert set(_styles(prepare_charts(mixed, tmp_path / "c.pptx", "es"))) == {ACCENT_1, "{11111111-2222-3333-4444-555555555555}"}
    assert len(MEDIUM_2) == 7


@pytest.mark.parametrize("xml", ["", "<", "<a:tblStyleLst", "<tblStyleLst/>", "<a:tblStyleLst " + "a" * 200_000, "\x00\xff"])
def test_broken_style_lists_do_not_stop_the_conversion(tmp_path, xml):
    src = tmp_path / "a.pptx"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr(TABLE_STYLES, xml)
        zf.writestr("ppt/slides/slide1.xml", f"<x>{ACCENT_1}</x>")
    assert prepare_charts(src, tmp_path / "b.pptx", "es") == src
