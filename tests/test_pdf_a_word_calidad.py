"""El DOCX de un PDF normal se lee en su orden y se parece al original. Sin modelos: el documento de Docling se hace a mano,
con los fallos que comete en los documentos de verdad."""
from __future__ import annotations

import io
from pathlib import Path

import pikepdf
import pytest

pytest.importorskip("docling_core")
docx = pytest.importorskip("docx")

from docling_core.types.doc import (BoundingBox, CoordOrigin, DocItemLabel, DoclingDocument, ProvenanceItem, Size, TableCell,  # noqa: E402
                                    TableData)

from tools.convert.documento_docx import docx_from_document  # noqa: E402
from tools.convert.enderezar import skew, straighten  # noqa: E402
from tools.convert.estructura import Box, improve, reading_order  # noqa: E402
from tools.convert.letras import PdfText  # noqa: E402

A4 = (595, 842)
FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold", "F3": "Times-Roman"}


def make_pdf(path: Path, pages: list[list[tuple]], sizes: list[tuple[float, float]] | None = None, extra: str = "", links: tuple = ()) -> Path:
    """Páginas con textos sueltos: (x, y, texto, fuente, tamaño)."""
    pdf = pikepdf.new()
    for n, texts in enumerate(pages):
        page = pdf.add_blank_page(page_size=(sizes or [A4] * len(pages))[n])
        page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary({f"/{k}": pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name(f"/{v}"), Encoding=pikepdf.Name.WinAnsiEncoding) for k, v in FONTS.items()}))
        ops = [extra]
        for x, y, text, font, size in texts:
            escaped = text.replace("(", "\\(").replace(")", "\\)")
            ops.append(f"BT /{font} {size} Tf {x} {y} Td ({escaped}) Tj ET")
        page.Contents = pdf.make_stream("\n".join(ops).encode("cp1252"))
        if links and n == 0:
            page.Annots = pdf.make_indirect(pikepdf.Array([pikepdf.Dictionary(
                Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Link, Rect=pikepdf.Array(box),
                A=pikepdf.Dictionary(S=pikepdf.Name.URI, URI=pikepdf.String(uri))) for box, uri in links]))
    pdf.save(path)
    return path


def make_doc(sizes: list[tuple[float, float]] = (A4,)) -> DoclingDocument:
    doc = DoclingDocument(name="prueba")
    for n, (w, h) in enumerate(sizes, 1):
        doc.add_page(page_no=n, size=Size(width=w, height=h))
    return doc


def prov(l: float, b: float, r: float, t: float, page: int = 1, span: tuple[int, int] = (0, 1)) -> ProvenanceItem:
    return ProvenanceItem(page_no=page, charspan=span, bbox=BoundingBox(l=l, b=b, r=r, t=t, coord_origin=CoordOrigin.BOTTOMLEFT))


def texts(doc) -> list[str]:
    return [item.text for item, _ in doc.iterate_items() if getattr(item, "text", "")]


# --- Orden de lectura ---


def order(*boxes: tuple[float, float, float, float]) -> list[int]:
    return reading_order([Box(l, b, r, t, i) for i, (l, b, r, t) in enumerate(boxes)])


def test_the_date_at_the_top_right_is_not_read_last():
    # Remite, asunto, saludo, cuerpo y, al final del orden de Docling, la fecha y el destinatario, arriba a la derecha.
    letter = [(78, 723, 203, 761), (78, 589, 245, 597), (78, 570, 150, 578), (78, 415, 517, 560), (349, 647, 501, 700), (349, 616, 506, 626)]
    assert order(*letter) == [0, 4, 5, 1, 2, 3]


def test_columns_are_read_one_after_the_other():
    assert order((110, 752, 484, 770), (56, 600, 286, 700), (56, 400, 286, 590), (309, 500, 539, 700), (309, 420, 539, 480)) == [0, 1, 2, 3, 4]
    # Un currículum con barra lateral: sus apartados no coinciden en altura con los de la columna principal.
    sidebar = [(40, 678, 95, 686), (40, 600, 139, 667), (40, 503, 118, 511), (40, 430, 162, 492)]
    main = [(304, 781, 527, 802), (303, 660, 535, 745), (303, 560, 532, 640), (303, 440, 496, 550), (303, 337, 467, 420)]
    assert order(*main, *sidebar)[-9:] == [0, 5, 6, 7, 8, 1, 2, 3, 4]


def test_labels_and_values_are_read_by_rows():
    # «Base imponible | 2.087,30 €»: Docling daba primero las tres etiquetas y luego los tres importes.
    assert order((397, 445, 461, 454), (423, 430, 461, 436), (425, 411, 461, 418), (497, 446, 541, 454), (505, 428, 541, 436),
                 (490, 409, 541, 418)) == [0, 3, 1, 4, 2, 5]


# --- Párrafos ---


CLAUSES = ["Primera. Objeto. El arrendador cede la vivienda al arrendatario, que la", "recibe en buen estado de uso.",
           "Segunda. Duración. El plazo será de un año desde la firma, prorrogable", "hasta un máximo de cinco años.",
           "Tercera. Renta. Se fija en 1.250,00 € al mes, pagaderos por adelantado."]


def test_joined_paragraphs_are_split_and_the_title_goes_first(tmp_path):
    lines = [(72, 700 - 14 * i - 8 * (i // 2), text, "F1", 11) for i, text in enumerate(CLAUSES)]
    src = make_pdf(tmp_path / "contrato.pdf", [[*lines, (160, 760, "CONTRATO DE ARRENDAMIENTO", "F2", 14), (290, 30, "1", "F1", 9)]])
    doc = make_doc()
    doc.add_text(DocItemLabel.TEXT, " ".join(CLAUSES), prov=prov(72, 620, 440, 710))
    doc.add_text(DocItemLabel.TEXT, "1", prov=prov(290, 28, 296, 38))
    doc.add_heading("CONTRATO DE ARRENDAMIENTO", prov=prov(160, 757, 390, 772))
    improve(doc, src)
    assert texts(doc) == ["CONTRATO DE ARRENDAMIENTO", " ".join(CLAUSES[:2]), " ".join(CLAUSES[2:4]), CLAUSES[4]]


def test_a_wrapped_paragraph_is_not_split(tmp_path):
    wrapped = ["La población de lince ibérico en Doñana ha crecido de forma sostenida, según", "Los censos de la Junta de Andalucía, que cada año recorren toda la comarca y",
               "Huelva, con más de ochocientos avistamientos."]
    src = make_pdf(tmp_path / "p.pdf", [[(72, 700 - 14 * i, text, "F1", 11) for i, text in enumerate(wrapped)]])
    doc = make_doc()
    doc.add_text(DocItemLabel.TEXT, " ".join(wrapped), prov=prov(72, 665, 480, 710))
    improve(doc, src)
    assert texts(doc) == [" ".join(wrapped)]


def test_signature_and_addressee_joined_by_docling_are_separated(tmp_path):
    src = make_pdf(tmp_path / "carta.pdf", [[(72, 760, "Ana Peña", "F1", 11), (300, 700, "Comunidad de propietarios", "F1", 11), (300, 686, "Calle Zurbano, 5", "F1", 11),
                                             (72, 640, "Le escribo para comunicarle que han aparecido humedades en la pared norte de mi casa.", "F1", 11),
                                             (72, 500, "Ana Peña", "F1", 11)]])
    doc = make_doc()
    doc.add_text(DocItemLabel.TEXT, "Ana Peña", prov=prov(72, 757, 120, 769))
    doc.add_text(DocItemLabel.TEXT, "Le escribo para comunicarle que han aparecido humedades en la pared norte de mi casa.", prov=prov(72, 637, 510, 649))
    item = doc.add_text(DocItemLabel.TEXT, "Ana Peña Comunidad de propietarios Calle Zurbano, 5", prov=prov(72, 497, 120, 509))
    item.prov.append(prov(300, 683, 430, 709))
    improve(doc, src)
    found = texts(doc)
    assert found[:3] == ["Ana Peña", "Comunidad de propietarios", "Calle Zurbano, 5"] and found[-1] == "Ana Peña" and len(found) == 5


def test_numbered_heading_taken_for_a_list(tmp_path):
    src = make_pdf(tmp_path / "p.pdf", [[(72, 700, "1. Introducción", "F2", 13), (72, 680, "El texto del apartado, que es mucho más largo que su título.", "F1", 11)]])
    doc = make_doc()
    group = doc.add_list_group()
    doc.add_list_item("Introducción", enumerated=True, marker="1.", parent=group, prov=prov(72, 697, 170, 711))
    doc.add_text(DocItemLabel.TEXT, "El texto del apartado, que es mucho más largo que su título.", prov=prov(72, 677, 380, 690))
    improve(doc, src)
    first = next(item for item, _ in doc.iterate_items())
    assert first.label == DocItemLabel.SECTION_HEADER and first.text == "1. Introducción"


# --- El DOCX ---


def test_paper_letter_bold_links_and_columns_of_signatures(tmp_path):
    src = make_pdf(tmp_path / "p.pdf", [[(72, 760, "Primera.", "F2", 12), (128, 760, "El arrendador cede la vivienda.", "F1", 12),
                                         (72, 730, "Condiciones en ejemplo.es", "F1", 12), (72, 700, "LA PARTE ARRENDADORA", "F1", 12),
                                         (330, 700, "LA PARTE ARRENDATARIA", "F1", 12), (300, 660, "Madrid, 3 de mayo", "F1", 12)],
                                        [(72, 500, "Anexo apaisado", "F2", 16)]], [A4, (842, 595)],
                   links=(((155, 725, 215, 742), "https://ejemplo.es/condiciones"),))
    doc = make_doc([A4, (842, 595)])
    doc.add_text(DocItemLabel.TEXT, "Primera. El arrendador cede la vivienda.", prov=prov(72, 757, 300, 771))
    doc.add_text(DocItemLabel.TEXT, "Condiciones en ejemplo.es", prov=prov(72, 727, 215, 741))
    doc.add_text(DocItemLabel.TEXT, "LA PARTE ARRENDADORA LA PARTE ARRENDATARIA", prov=prov(72, 697, 480, 711))
    doc.add_text(DocItemLabel.TEXT, "Madrid, 3 de mayo", prov=prov(300, 657, 400, 671))
    doc.add_heading("Anexo apaisado", prov=prov(72, 497, 200, 516, page=2))
    out = docx.Document(docx_from_document(doc, tmp_path / "p.docx", src))
    first, second = out.sections
    assert (round(first.page_width.pt), round(first.page_height.pt)) == A4 and (round(second.page_width.pt), round(second.page_height.pt)) == (842, 595)
    assert second.orientation == docx.enum.section.WD_ORIENT.LANDSCAPE
    assert out.styles["Normal"].font.name == "Arial" and out.styles["Normal"].font.size.pt == 12
    clause, link, signatures, date, annex = [p for p in out.paragraphs if p.text]
    assert [(r.text, bool(r.bold)) for r in clause.runs] == [("Primera. ", True), ("El arrendador cede la vivienda.", False)]
    assert link.hyperlinks[0].address == "https://ejemplo.es/condiciones" and link.hyperlinks[0].text == "ejemplo.es"
    assert signatures.text == "LA PARTE ARRENDADORA\tLA PARTE ARRENDATARIA"
    assert abs(signatures.paragraph_format.tab_stops[0].position.pt - (330 - 72)) < 2
    assert abs(date.paragraph_format.left_indent.pt - (300 - 72)) < 2
    assert annex.style.name == "Heading 1" and annex.runs[0].font.size.pt == 16


def table_doc(cells: list[tuple[int, int, int, int, str, bool, tuple]], rows: int, cols: int, box, page: int = 1, doc=None) -> DoclingDocument:
    doc = doc or make_doc()
    data = TableData(num_rows=rows, num_cols=cols, table_cells=[TableCell(
        text=text, start_row_offset_idx=r, end_row_offset_idx=r + rs, start_col_offset_idx=c, end_col_offset_idx=c + cs, row_span=rs, col_span=cs,
        column_header=head, bbox=BoundingBox(l=b[0], b=b[1], r=b[2], t=b[3], coord_origin=CoordOrigin.BOTTOMLEFT)) for r, c, rs, cs, text, head, b in cells])
    doc.add_table(data, prov=prov(*box, page=page))
    return doc


def test_merged_cells_widths_and_aligned_amounts(tmp_path):
    cells = [(0, 0, 1, 2, "Presupuesto", True, (77, 702, 140, 712)), (1, 0, 1, 1, "Silla ergonómica", False, (77, 682, 160, 692)),
             (1, 1, 1, 1, "1.189,90 €", False, (340, 682, 395, 692)), (2, 0, 1, 1, "Mesa", False, (77, 662, 105, 672)), (2, 1, 1, 1, "9,00 €", False, (363, 662, 395, 672))]
    src = make_pdf(tmp_path / "t.pdf", [[(b[0], b[1] + 2, text, "F2" if head else "F1", 11) for _, _, _, _, text, head, b in cells]])
    table = docx.Document(docx_from_document(table_doc(cells, 3, 2, (72, 657, 400, 717)), tmp_path / "t.docx", src)).tables[0]
    assert table.cell(0, 0)._tc is table.cell(0, 1)._tc and table.cell(0, 0).text == "Presupuesto"  # antes, repetido en cada celda
    assert table.cell(1, 0).width > 1.1 * table.cell(1, 1).width
    right = docx.enum.text.WD_ALIGN_PARAGRAPH.RIGHT
    assert table.cell(2, 1).paragraphs[0].alignment == right and table.cell(2, 0).paragraphs[0].alignment != right
    assert table.cell(0, 0).paragraphs[0].runs[0].bold and "tblHeader" in table.rows[0]._tr.xml


def test_a_table_that_goes_on_in_the_next_page_is_one(tmp_path):
    def page(rows, top):
        return [(r, c, 1, 1, text, r == 0, (77 + 200 * c, top - 20 * r - 12, 77 + 200 * c + 6 * len(text), top - 20 * r))
                for r, row in enumerate(rows) for c, text in enumerate(row)]

    one = page([("Municipio", "Viajeros"), ("Ávila", "11.411"), ("Arévalo", "13.737")], 200)
    two = page([("Municipio", "Viajeros"), ("Cebreros", "7.835")], 780)
    src = make_pdf(tmp_path / "t.pdf", [[(b[0], b[1] + 2, t, "F1", 11) for *_, t, _, b in cells] for cells in (one, two)])
    doc = table_doc(one, 3, 2, (72, 140, 400, 205), doc=make_doc([A4, A4]))
    table_doc(two, 2, 2, (72, 740, 400, 785), page=2, doc=doc)
    tables = docx.Document(docx_from_document(doc, tmp_path / "t.docx", src)).tables
    assert len(tables) == 1 and [row.cells[0].text for row in tables[0].rows] == ["Municipio", "Ávila", "Arévalo", "Cebreros"]


def test_a_word_split_by_a_narrow_cell_is_joined(tmp_path):
    lines = [(77, 700, "Infraestructu", "F1", 11), (77, 687, "ra", "F1", 11), (277, 700, "Importaciones", "F1", 11), (277, 687, "de vino", "F1", 11)]
    cells = [(0, 0, 1, 1, "Infraestructu ra", False, (77, 684, 145, 711)), (0, 1, 1, 1, "Importaciones de vino", False, (277, 684, 350, 711))]
    doc = table_doc(cells, 1, 2, (72, 680, 400, 715))
    improve(doc, make_pdf(tmp_path / "t.pdf", [lines]))
    assert [c.text for c in doc.tables[0].data.table_cells] == ["Infraestructura", "Importaciones de vino"]


def test_index_rows_have_a_dotted_tab(tmp_path):
    row = "1.1. Principales conclusiones" + "." * 60 + "3"
    src = make_pdf(tmp_path / "i.pdf", [[(72, 700, row, "F1", 11)]])
    doc = make_doc()
    doc.add_text(DocItemLabel.TEXT, row, prov=prov(72, 697, 420, 711))
    paragraph = docx.Document(docx_from_document(doc, tmp_path / "i.docx", src)).paragraphs[0]
    assert paragraph.text == "1.1. Principales conclusiones\t3"
    assert paragraph.paragraph_format.tab_stops[0].leader == docx.enum.text.WD_TAB_LEADER.DOTS


def test_pictures_keep_their_size_and_are_sharp(tmp_path):
    src = make_pdf(tmp_path / "f.pdf", [[]], extra="0.2 0.4 0.8 rg 100 400 288 144 re f")
    doc = make_doc()
    doc.add_picture(prov=prov(100, 400, 388, 544))
    shape = docx.Document(docx_from_document(doc, tmp_path / "f.docx", src)).inline_shapes[0]
    assert abs(shape.width.pt - 288) < 1 and abs(shape.height.pt - 144) < 1  # antes, al 75 % de su tamaño
    from PIL import Image

    blob = docx.Document(tmp_path / "f.docx").part.related_parts[shape._inline.graphic.graphicData.pic.blipFill.blip.embed].blob
    assert Image.open(io.BytesIO(blob)).width >= 288 / 72 * 150 - 2  # antes, 72 ppp


# --- Escaneos ---


def scan(path: Path, angle: float) -> Path:
    from PIL import Image, ImageDraw

    image = Image.new("L", (1240, 1754), 255)
    draw = ImageDraw.Draw(image)
    for line in range(28):  # renglones de palabras
        x = 150
        for word in range(9):
            width = 60 + 23 * ((line * 7 + word * 5) % 4)
            draw.rectangle((x, 200 + 45 * line, x + width, 216 + 45 * line), fill=20)
            x += width + 18
    buffer = io.BytesIO()
    image.rotate(angle, fillcolor=255, resample=2).save(buffer, "PNG")
    import img2pdf

    path.write_bytes(img2pdf.convert(buffer.getvalue(), layout_fun=img2pdf.get_fixed_dpi_layout_fun((150, 150))))
    return path


def test_a_crooked_scan_is_straightened_before_the_ocr(tmp_path):
    """Con unos grados de inclinación, Tesseract se salta párrafos enteros."""
    import pypdfium2 as pdfium

    crooked = scan(tmp_path / "torcido.pdf", 2.0)
    fixed = straighten(crooked, tmp_path)
    assert fixed != crooked and abs(skew(pdfium.PdfDocument(crooked)[0].render(scale=1.2).to_pil()) + 2.0) <= 0.3
    assert skew(pdfium.PdfDocument(fixed)[0].render(scale=1.2).to_pil()) == 0.0
    straight = scan(tmp_path / "recto.pdf", 0.0)
    digital = make_pdf(tmp_path / "digital.pdf", [[(72, 700, "Un documento con su texto de verdad.", "F1", 11)]])
    assert straighten(straight, tmp_path) == straight and straighten(digital, tmp_path) == digital


def test_ocr_words_give_paragraphs_too(tmp_path):
    words, y = [], 700.0
    for line in CLAUSES:
        x = 72.0
        for word in line.split():
            words.append((word, x, y, x + 5.2 * len(word), y + 8))
            x += 5.2 * len(word) + 3
        y -= 14
    src = scan(tmp_path / "e.pdf", 0.0)
    doc = make_doc()
    doc.add_text(DocItemLabel.TEXT, " ".join(CLAUSES), prov=prov(72, 640, 450, 710))
    improve(doc, src, {1: words})
    assert texts(doc) == [" ".join(CLAUSES[:2]), " ".join(CLAUSES[2:4]), CLAUSES[4]]
    with PdfText(src, {1: words}) as letters:
        assert letters.body().family == "Calibri" and 8 <= letters.body().size <= 13


# --- Texto que no lo es y texto que se queda en una imagen ---


def test_words_invented_by_the_ocr_are_dropped(tmp_path):
    """De la sombra de un recuadro, el OCR de Docling saca «ION» o «Ñ», que acababan en la tabla y en el texto."""
    cells = [(0, 0, 1, 1, "Barrio", True, (77, 452, 120, 466)), (0, 1, 1, 1, "Actos ION", True, (280, 400, 400, 470)), (1, 0, 1, 1, "Cascajos", False, (77, 412, 130, 426)),
             (1, 1, 1, 1, "42", False, (384, 412, 400, 426))]
    src = make_pdf(tmp_path / "p.pdf", [[(77, 455, "Barrio", "F2", 14), (360, 455, "Actos", "F2", 14), (77, 415, "Cascajos", "F1", 14), (384, 415, "42", "F1", 14)]], [(960, 540)])
    doc = table_doc(cells, 2, 2, (72, 400, 410, 470), doc=make_doc([(960, 540)]))
    doc.add_text(DocItemLabel.TEXT, "Ñ", prov=prov(500, 300, 520, 310))
    doc.add_text(DocItemLabel.TEXT, "El texto de verdad.", prov=prov(500, 200, 620, 214))
    improve(doc, src, {}, {1: [("ION", 285, 405, 330, 412), ("Ñ", 500, 300, 520, 310)]})
    assert texts(doc) == ["El texto de verdad."]
    header = doc.tables[0].data.table_cells[1]
    assert header.text == "Actos" and header.bbox.l > 350 and header.bbox.b > 440


def test_ocr_confidence_decides_only_where_there_is_text():
    from types import SimpleNamespace as N

    docling = pytest.importorskip("docling.datamodel.base_models")
    assert docling
    from docling_core.types.doc import BoundingBox

    from tools.convert.docling_util import _ocr_words

    def cell(text, ocr, confidence=1.0):
        rect = N(to_bounding_box=lambda: BoundingBox(l=0, t=0, r=10, b=10))
        return N(text=text, from_ocr=ocr, confidence=confidence, rect=rect)

    def page(no, *cells):
        return N(page_no=no, size=N(height=100), parsed_page=N(textline_cells=list(cells)))

    good, noise = _ocr_words([page(1, cell("Una diapositiva con su texto", False), cell("ION", True, 0.14), cell("OFIÑA", True, 0.92)),
                              page(2, cell("Pág. 2", False), cell("Un escaneo borroso, con mucho texto", True, 0.4))])
    assert [w[0] for w in good[1]] == ["OFIÑA"] and [w[0] for w in noise[1]] == ["ION"]
    assert [w[0] for w in good[2]] == ["Un escaneo borroso, con mucho texto"] and 2 not in noise


def test_the_text_of_a_card_is_not_left_in_a_picture(tmp_path):
    """Una ficha de color con su título y su frase: Docling la da como figura y el texto se quedaba en una imagen."""
    lines = [(100, 380, "Accesibilidad", "F2", 20), (90, 340, "Rampas y avisos en los doce", "F1", 14), (90, 322, "edificios antes del verano.", "F1", 14)]
    labels = [(600 + 60 * i, 120, f"T{i}", "F1", 12) for i in range(1, 5)] + [(560, 140 + 40 * i, str(i), "F1", 12) for i in range(6)] + [(620, 370, "Ventas por trimestre", "F1", 12)]
    src = make_pdf(tmp_path / "p.pdf", [[*lines, *labels]], [(960, 540)], extra="0.92 0.94 0.97 rg 60 200 260 240 re f 0 g")
    doc = make_doc([(960, 540)])
    card = doc.add_picture(prov=prov(60, 200, 320, 440))
    doc.add_heading("Accesibilidad", parent=card, prov=prov(100, 375, 225, 398))
    doc.add_text(DocItemLabel.TEXT, "Rampas y avisos en los doce edificios antes del verano.", parent=card, prov=prov(90, 318, 280, 354))
    chart = doc.add_picture(prov=prov(550, 110, 900, 390))
    doc.add_text(DocItemLabel.TEXT, "Ventas por trimestre", parent=chart, prov=prov(620, 366, 740, 380))
    improve(doc, src)
    assert texts(doc) == ["Accesibilidad", "Rampas y avisos en los doce edificios antes del verano."] and len(doc.pictures) == 1
