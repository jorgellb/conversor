"""Los Word que se escriben de cero (transcripciones, OCR, resúmenes, actas, traducciones, fichas y exámenes; D-428)."""
import ast
from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Mm

from tools import word

ROOT = Path(__file__).resolve().parents[1] / "packages/tools/tools"


def written(tmp_path, title, language, *paragraphs):
    doc = word.new(title, language)
    for text in paragraphs:
        doc.add_paragraph(text)
    word.save(doc, tmp_path / "x.docx")
    return Document(str(tmp_path / "x.docx"))


def test_a_new_document_is_a4_and_says_nothing_of_its_template(tmp_path):
    doc = written(tmp_path, "Reunión", "es", "Buenos días.")
    page, props = doc.sections[0], doc.core_properties
    assert (round(page.page_width / Mm(1)), round(page.page_height / Mm(1))) == (210, 297)
    assert props.title == "Reunión" and not props.author and not props.comments and props.created.year >= 2026
    assert doc.paragraphs[0].style.name == "Heading 1"
    written(tmp_path, "a" * 400, "es")  # un título más largo de lo que admite la ficha del documento


@pytest.mark.parametrize("language, attribute, code", [
    ("es", "w:val", "es-ES"), ("spa", "w:val", "es-ES"), ("pt-BR", "w:val", "pt-BR"), ("ja", "w:eastAsia", "ja-JP"), ("ar", "w:bidi", "ar-SA")])
def test_the_spelling_checker_knows_the_language(tmp_path, language, attribute, code):
    lang = written(tmp_path, "x", language).styles["Normal"].element.rPr.find(qn("w:lang"))
    assert lang.get(qn(attribute)) == code


def test_arabic_and_hebrew_run_from_right_to_left(tmp_path):
    doc = word.new("اجتماع", "ar")
    p = doc.add_paragraph()
    p.add_run("[00:00] ")
    p.add_run("مرحبا")
    p.add_run(" LibriVox")
    p.paragraph_format.space_after = Mm(2)
    doc.add_paragraph("Transcripción automática · árabe")
    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    table.rows[0].cells[0].text = "שלום"
    word.save(doc, tmp_path / "x.docx")
    back = Document(str(tmp_path / "x.docx"))
    title, mixed, latin = back.paragraphs
    assert title._p.pPr.find(qn("w:bidi")) is not None and latin._p.find(f".//{qn('w:bidi')}") is None
    assert [c.tag for c in mixed._p.pPr] == [qn("w:bidi"), qn("w:spacing")]
    assert [r._r.find(f".//{qn('w:rtl')}") is not None for r in mixed.runs] == [True, True, False]
    assert [c.tag for c in back.tables[0]._tbl.tblPr][:2] == [qn("w:tblStyle"), qn("w:bidiVisual")]


def test_every_tool_that_writes_text_uses_it():
    """python-docx abre su plantilla en tamaño carta: solo pdf-a-word, que pone el de cada página, la usa directamente."""
    loose = [str(p.relative_to(ROOT)) for p in ROOT.rglob("*.py") if "Document()" in p.read_text("utf-8")
             and any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Document" and not n.args for n in ast.walk(ast.parse(p.read_text("utf-8"))))]
    assert sorted(loose) == ["convert/documento_docx.py", "word.py"]
