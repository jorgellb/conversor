"""Un PDF de diapositivas vuelve a PowerPoint con su aspecto y con todo su texto editable. Sin modelos: el documento de
Docling se hace a mano, como lo da él."""
from __future__ import annotations

import io
from pathlib import Path

import pikepdf
import pytest

pytest.importorskip("docling_core")
pptx = pytest.importorskip("pptx")

from docling_core.types.doc import DocItemLabel, DoclingDocument  # noqa: E402
from test_pdf_a_word_calidad import make_doc, make_pdf, prov, table_doc  # noqa: E402

from tools.convert.documento_pptx import pptx_from_document  # noqa: E402

SLIDE = (960, 540)


def slides(doc: DoclingDocument, src: Path, **more):
    return list(pptx.Presentation(pptx_from_document(doc, src, src.with_suffix(".pptx"), **more)).slides)


def boxes(slide) -> dict[str, object]:
    return {s.text_frame.text: s for s in slide.shapes if s.has_text_frame and s.text_frame.text}


def slides_width(src: Path, doc: DoclingDocument) -> float:
    return points(pptx.Presentation(pptx_from_document(doc, src, src.with_suffix(".pptx"))).slide_width)


def points(value: int) -> float:
    return value / 12700


def test_colours_fonts_and_title(tmp_path):
    ink = "0.96 0.94 0.9 rg 0 0 960 540 re f 0.07 0.24 0.41 rg 0 440 960 100 re f 0.94 0.58 0.12 rg 60 200 80 80 re f 1 1 1 rg"
    src = make_pdf(tmp_path / "p.pdf", [[(40, 480, "Tres prioridades para el año", "F2", 32), (60, 380, "Accesibilidad en los edificios", "F1", 20)]], [SLIDE], extra=ink)
    doc = make_doc([SLIDE])
    doc.add_text(DocItemLabel.TEXT, "Accesibilidad en los edificios", prov=prov(60, 375, 330, 398))
    doc.add_heading("Tres prioridades para el año", prov=prov(40, 472, 470, 510))
    slide, = slides(doc, src)
    assert str(slide.background.fill.fore_color.rgb) == "F5F0E6"  # antes, fondo blanco
    title = slide.shapes.title
    run = title.text_frame.paragraphs[0].runs[0]
    assert title.text_frame.text == "Tres prioridades para el año" and (run.font.name, run.font.size.pt, run.font.bold) == ("Arial", 32, True)
    assert str(run.font.color.rgb) == "FFFFFF"  # antes, negro
    assert not title.text_frame.word_wrap and abs(points(title.left) - 40) < 3  # antes se partía en dos líneas
    shapes = [s for s in slide.shapes if s._element.xpath("./p:spPr/a:custGeom")]
    colors = [str(s.fill.fore_color.rgb) for s in shapes]
    assert colors == ["123D69", "F0941F"] and abs(points(shapes[1].left) - 60) < 1 and abs(points(shapes[1].width) - 80) < 1  # antes no estaban
    order = [s.shape_id for s in slide.shapes]
    assert order.index(title.shape_id) > order.index(shapes[-1].shape_id)  # el texto, encima


def test_a_list_is_one_box_with_real_bullets(tmp_path):
    rows = [(60, 400, "•", "F1", 20), (84, 400, "Presencia en 14 provincias", "F1", 20), (60, 360, "•", "F1", 20), (84, 360, "Crecimiento del 12 %", "F1", 20)]
    src = make_pdf(tmp_path / "p.pdf", [rows], [SLIDE])
    doc = make_doc([SLIDE])
    group = doc.add_list_group()
    doc.add_list_item("Presencia en 14 provincias", parent=group, marker="·", prov=prov(60, 395, 330, 418))
    doc.add_list_item("Crecimiento del 12 %", parent=group, marker="·", prov=prov(60, 355, 290, 378))
    slide, = slides(doc, src)
    (text, shape), = boxes(slide).items()
    assert text == "Presencia en 14 provincias\nCrecimiento del 12 %" and abs(points(shape.left) - 60) < 2
    first, second = shape.text_frame.paragraphs
    assert 'char="•"' in first._p.xml  # y no como texto
    assert abs(points(int(first._p.pPr.get("marL"))) - 24) < 2 and second.space_before.pt > 5


def test_table_keeps_merged_cells_and_height(tmp_path):
    cells = [(0, 0, 1, 2, "Presupuesto de 2027", True, (277, 452, 400, 466)), (1, 0, 1, 1, "Maquinaria", False, (77, 412, 150, 426)),
             (1, 1, 1, 1, "570.000 €", False, (520, 412, 595, 426)), (2, 0, 1, 1, "Total", False, (77, 372, 110, 386)), (2, 1, 1, 1, "1.215.000 €", False, (510, 372, 595, 386))]
    src = make_pdf(tmp_path / "t.pdf", [[(b[0], b[1] + 3, text, "F2" if head else "F1", 14) for _, _, _, _, text, head, b in cells]], [SLIDE],
                   extra="0.3 0.5 0.74 rg 72 440 528 40 re f 0 g")
    slide, = slides(table_doc(cells, 3, 2, (72, 360, 600, 480), doc=make_doc([SLIDE])), src)
    shape = next(s for s in slide.shapes if s.has_table)
    table = shape.table
    assert table.cell(0, 0).is_merge_origin and table.cell(0, 1).is_spanned
    assert abs(sum(points(r.height) for r in table.rows) - 120) < 2 and all(abs(points(r.height) - 40) < 6 for r in table.rows)
    assert str(table.cell(0, 0).fill.fore_color.rgb) == "4D80BD"
    run = table.cell(2, 1).text_frame.paragraphs[0].runs[0]
    assert run.font.size.pt == 14 and table.cell(2, 1).text_frame.paragraphs[0].alignment == pptx.enum.text.PP_ALIGN.RIGHT


def test_a_full_page_photo_is_kept(tmp_path):
    from PIL import Image

    path = make_pdf(tmp_path / "f.pdf", [[(80, 250, "¿Preguntas?", "F1", 44)]], [SLIDE])
    buffer = io.BytesIO()
    Image.effect_noise((480, 270), 60).convert("RGB").save(buffer, "JPEG")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        image = pdf.make_stream(buffer.getvalue(), Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=480, Height=270, BitsPerComponent=8,
                                ColorSpace=pikepdf.Name.DeviceRGB, Filter=pikepdf.Name.DCTDecode)
        pdf.pages[0].Resources.XObject = pikepdf.Dictionary(Im1=image)
        pdf.pages[0].contents_add(b"q 960 0 0 540 0 0 cm /Im1 Do Q", prepend=True)
        pdf.save(path)
    doc = make_doc([SLIDE])
    doc.add_heading("¿Preguntas?", prov=prov(80, 240, 330, 295))
    slide, = slides(doc, path)
    photo = next(s for s in slide.shapes if s.shape_type == 13)
    assert (round(points(photo.width)), round(points(photo.height))) == SLIDE  # antes desaparecía
    ids = [s.shape_id for s in slide.shapes]
    assert ids.index(photo.shape_id) < ids.index(slide.shapes.title.shape_id)


def test_footers_and_parts_of_a_paragraph(tmp_path):
    from docling_core.types.doc import ContentLayer

    src = make_pdf(tmp_path / "p.pdf", [[(60, 300, "Empieza en esta página y", "F1", 16), (60, 20, "Memoria 2026", "F1", 10)], [(60, 480, "termina en la siguiente.", "F1", 16)]], [SLIDE] * 2)
    doc = make_doc([SLIDE] * 2)
    item = doc.add_text(DocItemLabel.TEXT, "Empieza en esta página y termina en la siguiente.", prov=prov(60, 296, 260, 316, span=(0, 24)))
    item.prov.append(prov(60, 476, 260, 496, page=2, span=(25, 49)))
    doc.add_text(DocItemLabel.PAGE_FOOTER, "Memoria 2026", prov=prov(60, 17, 130, 30), content_layer=ContentLayer.FURNITURE)
    first, second = slides(doc, src)
    assert set(boxes(first)) == {"Empieza en esta página y", "Memoria 2026"} and set(boxes(second)) == {"termina en la siguiente."}


def test_slides_with_the_page_as_background(tmp_path):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (96, 54), "navy").save(buffer, "PNG")
    src = make_pdf(tmp_path / "p.pdf", [[(60, 300, "Texto", "F1", 16)]], [SLIDE], extra="1 0 0 rg 10 10 50 50 re f 0 g")
    doc = make_doc([SLIDE])
    doc.add_text(DocItemLabel.TEXT, "Texto", prov=prov(60, 296, 110, 316))
    slide, = slides(doc, src, backgrounds=[buffer.getvalue()])
    assert [s.shape_type for s in slide.shapes][0] == 13 and len(slide.shapes) == 2


def test_a_page_inside_a_form_keeps_its_shapes(tmp_path):
    """Al reprocesar un PDF, la página puede quedar dentro de un formulario: se perdían las formas y el texto blanco no se veía."""
    drawn = "0.6 0.16 0.24 rg 0 460 960 80 re f 0.12 0.4 0.63 rg 100 200 300 120 re f 1 1 1 rg"
    src = make_pdf(tmp_path / "p.pdf", [[(400, 490, "Las aulas", "F2", 30)]], [(960, 540)], extra=drawn)
    wrapped = tmp_path / "forma.pdf"
    with pikepdf.open(src) as pdf, pikepdf.new() as out:
        page = out.add_blank_page(page_size=(960, 540))
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Fx=out.copy_foreign(pdf.pages[0].as_form_xobject())))
        page.Contents = out.make_stream(b"q 0.5 0 0 0.5 240 270 cm /Fx Do Q")  # a la mitad, arriba y en el centro
        out.save(wrapped)

    def shapes(path: Path) -> list[tuple]:
        doc = make_doc([(960, 540)])
        doc.add_heading("Las aulas", prov=prov(400, 484, 540, 514) if path == src else prov(440, 512, 510, 527))
        scale = 960 / slides_width(path, doc)
        return [(str(x.fill.fore_color.rgb), *(round(v * scale) for v in (points(x.left), points(x.top), points(x.width), points(x.height))))
                for x in slides(doc, path)[0].shapes if not x.has_text_frame or not x.text_frame.text]

    assert shapes(src) == [("99293D", 0, 0, 960, 80), ("1F66A1", 100, 220, 300, 120)]
    assert shapes(wrapped) == [("99293D", 240, 0, 480, 40), ("1F66A1", 290, 110, 150, 60)]
