"""Una presentación en PDF, en Word (D-385): cada diapositiva en su página, con su fondo, sus columnas y sus fichas. Sin
modelos: el documento de Docling se hace a mano."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pikepdf
import pytest

pytest.importorskip("docling_core")
docx = pytest.importorskip("docx")

from docling_core.types.doc import DocItemLabel  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from PIL import Image  # noqa: E402

from test_pdf_a_word_calidad import make_doc, make_pdf, prov, table_doc  # noqa: E402
from tools.convert.documento_diapositivas import Block, Grid, arrange  # noqa: E402
from tools.convert.documento_docx import docx_from_document  # noqa: E402
from tools.convert.estructura import improve, is_deck  # noqa: E402
from tools.convert.letras import PdfText, family_name  # noqa: E402

SLIDE = (960, 540)
NAVY, WINE, BLUE = "0.08 0.16 0.27 rg", "0.6 0.16 0.24 rg", "0.12 0.4 0.63 rg"


def fill(color: str, l: float, b: float, w: float, h: float) -> str:
    return f"{color} {l} {b} {w} {h} re f 0 g\n"


def convert(doc, src: Path, **more):
    return docx.Document(docx_from_document(doc, src.with_suffix(".docx"), src, **more))


def shade(cell) -> str | None:
    found = cell._tc.tcPr.find(qn("w:shd")) if cell._tc.tcPr is not None else None
    return None if found is None else found.get(qn("w:fill"))


def backgrounds(document) -> list:
    return document.element.body.findall(f".//{qn('wp:anchor')}")


def background_images(path: Path) -> list[Image.Image]:
    with zipfile.ZipFile(path) as zf:
        return [Image.open(io.BytesIO(zf.read(n))).convert("RGB") for n in sorted(zf.namelist()) if n.startswith("word/media/")]


def written(cell) -> list[str]:
    return [p.text for p in cell.paragraphs if p.text]


def color(run) -> str | None:
    return str(run.font.color.rgb) if run.font.color is not None and run.font.color.rgb is not None else None


def breaks(document) -> int:
    return sum(p.paragraph_format.page_break_before is True for p in document.paragraphs)


def test_what_is_a_deck(tmp_path):
    def check(size, letter: float) -> bool:
        src = make_pdf(tmp_path / "p.pdf", [[(60, 300, "Un texto corriente de la hoja", "F1", letter)]], [size])
        with PdfText(src) as letters:
            return is_deck(make_doc([size]), letters)

    assert check(SLIDE, 18) and check((720, 540), 16) and check((842, 595), 18)
    assert not check((842, 595), 11) and not check((595, 842), 18) and not check(SLIDE, 9)  # informes apaisados y hojas de pie


def test_every_slide_starts_on_its_page_with_its_background(tmp_path):
    """La portada, corta, y la siguiente salían en la misma página, y el texto blanco, en negro sobre blanco."""
    src = make_pdf(tmp_path / "p.pdf", [[(80, 320, "Resultados del año", "F2", 40)], [(80, 460, "Qué ha cambiado", "F2", 28)], []], [SLIDE] * 3)
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        page.Contents = pdf.make_stream((fill(NAVY, 0, 0, 960, 540)).encode() + b"1 1 1 rg\n" + page.Contents.read_bytes())
        pdf.save(src)
    doc = make_doc([SLIDE] * 3)
    doc.add_heading("Resultados del año", prov=prov(80, 312, 440, 350))
    doc.add_heading("Qué ha cambiado", prov=prov(80, 454, 310, 482, 2))
    out = convert(doc, src)
    assert breaks(out) == 2 and len(backgrounds(out)) == 1
    assert next(color(r) for p in out.paragraphs for r in p.runs if r.text.startswith("Resultados")) == "FFFFFF"
    assert background_images(src.with_suffix(".docx"))[0].getpixel((3, 3)) == (20, 41, 69)
    # En RTF, sin fondo: el texto no puede quedarse en blanco.
    plain = convert(doc, src, scenery=False)
    assert not backgrounds(plain) and next(color(r) for p in plain.paragraphs for r in p.runs if r.text.startswith("Resultados")) != "FFFFFF"


@pytest.mark.parametrize("wrapped", [False, True])
def test_the_background_has_the_band_and_not_the_texts_or_the_cards(tmp_path, wrapped):
    """También si el PDF lleva toda la página dentro de un formulario."""
    drawn = fill(WINE, 0, 460, 960, 80) + fill(BLUE, 60, 200, 300, 120)
    src = make_pdf(tmp_path / "p.pdf", [[(400, 490, "Las aulas", "F2", 30), (90, 255, "Haro", "F1", 20), (60, 100, "Las dos tienen proyector", "F1", 20)]], [SLIDE], extra=drawn)
    if wrapped:
        with pikepdf.open(src) as pdf, pikepdf.new() as out:
            page = out.add_blank_page(page_size=SLIDE)
            page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Fx=out.copy_foreign(pdf.pages[0].as_form_xobject())))
            page.Contents = out.make_stream(b"q /Fx Do Q")
            src = tmp_path / "forma.pdf"
            out.save(src)
    doc = make_doc([SLIDE])
    doc.add_heading("Las aulas", prov=prov(400, 484, 540, 514))
    doc.add_text(DocItemLabel.TEXT, "Haro", prov=prov(90, 250, 136, 272))
    doc.add_text(DocItemLabel.TEXT, "Las dos tienen proyector", prov=prov(60, 95, 290, 117))
    out = convert(doc, src)
    image = background_images(src.with_suffix(".docx"))[0]
    w, h = image.size
    assert len(backgrounds(out)) == 1 and w >= 1900
    band = image.crop((0, 0, w, int(h * 75 / 540)))
    assert max(abs(a - b) for a, b in zip(band.resize((1, 1)).getpixel((0, 0)), (153, 41, 61), strict=True)) < 4
    assert all(low > 245 for low, _ in image.crop((0, int(h * 90 / 540), w, h)).getextrema())
    assert [shade(c) for t in out.tables for c in t.rows[0].cells] == ["1F66A1"]


def test_columns_stay_side_by_side(tmp_path):
    left, right = ["Dos mercados nuevos", "Dos turnos en la planta"], ["La cosecha ha sido menor", "Faltan dos personas"]
    lines = [(60, 400 - 40 * i, x, "F1", 20) for i, x in enumerate(left)] + [(520, 400 - 40 * i, x, "F1", 20) for i, x in enumerate(right)]
    src = make_pdf(tmp_path / "p.pdf", [[(60, 470, "Este año", "F2", 32), *lines]], [SLIDE])
    doc = make_doc([SLIDE])
    doc.add_heading("Este año", prov=prov(60, 462, 200, 494))
    for x, y, text, *_ in lines:
        doc.add_list_item(text, marker="•", prov=prov(x, y - 5, x + 240, y + 17))
    out = convert(doc, src)
    assert len(out.tables) == 1 and [written(c) for c in out.tables[0].rows[0].cells] == [left, right]
    assert all(p.style.name == "List Bullet" for c in out.tables[0].rows[0].cells for p in c.paragraphs)
    borders = out.tables[0]._tbl.tblPr.find(qn("w:tblBorders"))
    assert borders is None and out.tables[0].style.name == "Normal Table"


def test_where_columns_start_and_end():
    def shape(*boxes) -> list:
        return [[len(row) for row in x.rows] if isinstance(x, Grid) else x.item for x in arrange([Block(i, *box) for i, box in enumerate(boxes)], 9, 480)]

    title, aside = (60, 470, 200, 500), (60, 250, 300, 320)
    # Un título a la izquierda con tres frases a su derecha: la primera, más alta que el título, también es de esa columna.
    assert shape(aside, (400, 380, 700, 400), (400, 290, 700, 310), (400, 150, 700, 170)) == [[1, 2, 1]]
    assert shape(title, aside, (400, 260, 700, 320)) == [0, [2]]  # el título de la diapositiva no entra en la tabla
    columns = (60, 250, 200, 320), (380, 250, 500, 320), (700, 250, 850, 320)
    assert shape((380, 470, 580, 500), *columns) == [0, [3]]  # ni si está centrado y empieza donde la columna del medio
    assert shape((600, 470, 850, 500), *columns) == [0, [3]]  # ni una fecha arriba a la derecha
    assert shape(aside, (400, 260, 700, 320), (60, 100, 200, 120)) == [[2], 2]  # ni una nota suelta debajo
    assert shape(aside, (400, 260, 700, 320), (60, 225, 200, 245)) == [[2, 1]]  # pero sí el punto siguiente de la lista
    assert shape(aside, (400, 260, 700, 320), (60, 100, 600, 120)) == [[2], 2]  # algo que cruza el hueco lo acaba


def test_a_photo_on_half_the_slide_is_a_picture_and_not_the_background(tmp_path):
    src = make_pdf(tmp_path / "p.pdf", [[(60, 470, "La planta nueva", "F2", 32), (60, 380, "Tiene dos líneas", "F1", 20)]], [SLIDE])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        photo = pdf.make_stream(bytes((90, 120, 60)) * 4, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=2, Height=2,
                                ColorSpace=pikepdf.Name.DeviceRGB, BitsPerComponent=8)
        page.Resources.XObject = pikepdf.Dictionary(Im=photo)
        page.Contents = pdf.make_stream(b"q 480 0 0 540 480 0 cm /Im Do Q\n" + page.Contents.read_bytes())
        pdf.save(src)
    doc = make_doc([SLIDE])
    doc.add_heading("La planta nueva", prov=prov(60, 462, 310, 494))
    doc.add_text(DocItemLabel.TEXT, "Tiene dos líneas", prov=prov(60, 375, 210, 397))
    doc.add_picture(prov=prov(480, 0, 960, 540))
    out = convert(doc, src)
    assert not backgrounds(out) and len(out.inline_shapes) == 1
    left, right = out.tables[0].rows[0].cells
    assert written(left) == ["La planta nueva", "Tiene dos líneas"] and right._tc.find(f".//{qn('wp:inline')}") is not None


def test_a_deck_that_cannot_be_arranged_is_written_as_before(tmp_path, monkeypatch):
    src = make_pdf(tmp_path / "p.pdf", [[(80, 320, "Resultados del año", "F2", 40)]], [SLIDE])
    doc = make_doc([SLIDE])
    doc.add_heading("Resultados del año", prov=prov(80, 312, 440, 350))
    monkeypatch.setattr("tools.convert.documento_diapositivas.bands", lambda _: 1 / 0)
    assert [p.text for p in convert(doc, src).paragraphs] == ["Resultados del año"]


def test_cards_keep_their_place_their_color_and_their_caption(tmp_path):
    drawn, lines, doc = "", [], make_doc([SLIDE])
    doc.add_heading("Las cifras", prov=prov(60, 462, 220, 494))
    for i, (number, name, note) in enumerate([("4,8 M", "Ventas", "11 % más"), ("312", "Clientes", "27 nuevos"), ("1,2 M", "Botellas", "Casi todas")]):
        x = 60 + 290 * i
        drawn += fill(BLUE, x, 300, 260, 110)
        wide = 20 * len(number)
        lines += [(x + 130 - wide / 2, 360, number, "F2", 36), (x + 95, 315, name, "F1", 18), (x + 100, 270, note, "F1", 12)]
        doc.add_text(DocItemLabel.TEXT, number, prov=prov(x + 130 - wide / 2, 352, x + 130 + wide / 2, 388))
        doc.add_text(DocItemLabel.TEXT, name, prov=prov(x + 95, 310, x + 165, 330))
        doc.add_text(DocItemLabel.TEXT, note, prov=prov(x + 100, 266, x + 160, 280))
    src = make_pdf(tmp_path / "p.pdf", [[(60, 470, "Las cifras", "F2", 32), *lines]], [SLIDE], extra=drawn)
    out = convert(doc, src)
    table = out.tables[0]
    assert [written(c) for c in table.rows[0].cells] == [["4,8 M", "Ventas"], [], ["312", "Clientes"], [], ["1,2 M", "Botellas"]]
    assert [shade(c) for c in table.rows[0].cells] == ["1F66A1", None] * 2 + ["1F66A1"]
    assert [written(c) for c in table.rows[1].cells][::2] == [["11 % más"], ["27 nuevos"], ["Casi todas"]] and shade(table.rows[1].cells[0]) is None
    assert [round(c.width.pt) for c in table.columns] == pytest.approx([260, 30, 260, 30, 260], abs=3) and table.rows[0].height.pt == pytest.approx(110, abs=3)
    assert all(p.alignment == docx.enum.text.WD_ALIGN_PARAGRAPH.CENTER for p in table.rows[0].cells[0].paragraphs)


def test_a_card_that_docling_gives_as_a_picture_is_text_only_in_a_deck(tmp_path):
    def pictures(size, letter) -> int:
        drawn = fill(BLUE, 60, 300, 260, 110)
        src = make_pdf(tmp_path / "p.pdf", [[(140, 360, "1,2 M", "F2", 36), (150, 315, "Botellas", "F1", 18), (60, 100, "El texto corriente de la hoja, más largo que la ficha", "F1", letter)]],
                       [size], extra=drawn)
        doc = make_doc([size])
        card = doc.add_picture(prov=prov(60, 300, 320, 410))
        doc.add_text(DocItemLabel.TEXT, "1,2 M", parent=card, prov=prov(140, 352, 240, 388))
        doc.add_text(DocItemLabel.TEXT, "Botellas", parent=card, prov=prov(150, 310, 220, 330))
        improve(doc, src)
        return len(doc.pictures)

    assert pictures(SLIDE, 20) == 0 and pictures((595, 842), 11) == 1


def test_numbers_are_their_own_bullet_and_bullets_have_the_color_of_their_text(tmp_path):
    src = make_pdf(tmp_path / "p.pdf", [[(60, 400, "01 Por qué ahora", "F1", 24), (60, 340, "Quedan noventa plazas", "F1", 24)]], [SLIDE],
                   extra=fill(NAVY, 0, 0, 960, 540) + "1 1 1 rg")
    doc = make_doc([SLIDE])
    doc.add_list_item("01 Por qué ahora", marker="", prov=prov(60, 394, 250, 420))
    doc.add_list_item("Quedan noventa plazas", marker="·", prov=prov(60, 334, 310, 360))
    number, bullet = [p for p in convert(doc, src).paragraphs if p.text]
    assert number.style.name == "Normal" and bullet.style.name == "List Bullet"
    assert bullet._p.pPr.find(f"{qn('w:rPr')}/{qn('w:color')}").get(qn("w:val")) == "FFFFFF"


def test_a_table_of_colored_rows_has_no_black_lines(tmp_path):
    cells = [(0, 0, 1, 1, "Mercado", True, (60, 380, 300, 420)), (0, 1, 1, 2, "2026", True, (300, 380, 540, 420)),
             (1, 0, 2, 1, "España", False, (60, 340, 300, 380)), (1, 1, 2, 2, "2.240", False, (300, 340, 540, 380))]
    texts = [(70, 395, "Mercado", "F1", 18), (310, 395, "2026", "F1", 18), (70, 355, "España", "F1", 18), (310, 355, "2.240", "F1", 18)]
    colored = make_pdf(tmp_path / "a.pdf", [texts], [SLIDE], extra=fill("0.7 0.8 0.9 rg", 60, 340, 480, 80))
    plain = make_pdf(tmp_path / "b.pdf", [texts], [SLIDE])

    def border(src):
        found = convert(table_doc(cells, 2, 2, (60, 340, 540, 420), doc=make_doc([SLIDE])), src).tables[0]._tbl.tblPr.find(qn("w:tblBorders"))
        return None if found is None else found[0].get(qn("w:color"))

    assert border(colored) == "FFFFFF" and border(plain) is None


def test_a_table_beside_a_text_leaves_no_empty_line_in_its_cell(tmp_path):
    cells = [(0, 0, 1, 1, "Mercado", True, (500, 380, 700, 420)), (0, 1, 1, 2, "2026", True, (700, 380, 900, 420)),
             (1, 0, 2, 1, "España", False, (500, 340, 700, 380)), (1, 1, 2, 2, "2.240", False, (700, 340, 900, 380))]
    src = make_pdf(tmp_path / "p.pdf", [[(60, 390, "Crece en todos", "F1", 20), (510, 395, "Mercado", "F1", 18), (710, 395, "2026", "F1", 18),
                                         (510, 355, "España", "F1", 18), (710, 355, "2.240", "F1", 18)]], [SLIDE])
    doc = table_doc(cells, 2, 2, (500, 340, 900, 420), doc=make_doc([SLIDE]))
    doc.add_text(DocItemLabel.TEXT, "Crece en todos", prov=prov(60, 385, 200, 407))
    text, table = convert(doc, src).tables[0].rows[0].cells
    assert written(text) == ["Crece en todos"] and [c.text for c in table.tables[0].rows[1].cells] == ["España", "2.240"]
    assert [x.tag.rsplit("}", 1)[1] for x in table._tc][-2:] == ["tbl", "p"] and table.paragraphs[-1].paragraph_format.line_spacing.pt == 2


def test_a_scanned_slide_does_not_repeat_its_text_in_the_background(tmp_path):
    """La imagen de un escaneo lleva el texto dentro: de fondo va solo su color, y el texto, en blanco si es oscuro."""
    src = tmp_path / "p.pdf"
    Image.new("RGB", (960, 540), (20, 41, 69)).save(src, resolution=72)
    doc = make_doc([SLIDE])
    doc.add_heading("Resultados", prov=prov(80, 312, 440, 350))
    out = convert(doc, src, words={1: [("Resultados", 80, 312, 440, 350)]})
    assert len(backgrounds(out)) == 1 and background_images(src.with_suffix(".docx"))[0].size == (8, 8)
    assert [color(r) for p in out.paragraphs for r in p.runs if r.text] == ["FFFFFF"]


def test_the_name_says_if_a_letter_has_serifs():
    """LibreOffice no lo marca en el PDF: Noto Serif salía en Calibri."""
    assert [family_name(x, 4) for x in ("NotoSerif-Regular", "NotoSans-Regular", "DejaVuSansMono", "MonotypeCorsiva")] == ["Times New Roman", "Calibri", "Courier New", "Calibri"]
