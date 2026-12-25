"""unir-word (D-476): cada documento entra entero, con su aspecto, y nada de lo que se llama igual en dos se mezcla."""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import docx
import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from PIL import Image

from core.errors import ErrorCode, ToolError

LO = Path("/usr/lib/libreoffice/program")
needs_lo = pytest.mark.skipif(not (shutil.which("soffice") and any(LO.glob("libswlo.so"))), reason="LibreOffice con Writer no instalado")
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _doc(path: Path, *paragraphs: str, font: str | None = None, size: int = 11, header: str | None = None):
    d = docx.Document()
    if font:
        d.styles["Normal"].font.name, d.styles["Normal"].font.size = font, Pt(size)
    if header is not None:
        d.sections[0].header.paragraphs[0].text = header
    for text in paragraphs:
        d.add_paragraph(text)
    d.save(path)
    return d


def _merge(make_ctx, paths, **options):
    [out] = run("unir-word", make_ctx("unir-word", paths, options))
    return docx.Document(out["path"]), out


def _xml(out, part: str) -> str:
    with zipfile.ZipFile(out["path"]) as zf:
        return zf.read(part).decode()


def _field(paragraph, code: str) -> None:
    run_ = paragraph.add_run()
    for kind, text in (("begin", None), (None, code), ("end", None)):
        e = OxmlElement("w:fldChar" if kind else "w:instrText")
        if kind:
            e.set(qn("w:fldCharType"), kind)
        else:
            e.text = text
        run_._r.append(e)


def test_documents_follow_each_other_in_order_each_with_its_page(make_ctx, tmp_path):
    a, b, c = tmp_path / "a.docx", tmp_path / "b.docx", tmp_path / "c.docx"
    _doc(a, "Primero")
    d = _doc(b, "Segundo")
    d.sections[0].orientation, d.sections[0].page_width, d.sections[0].page_height = WD_ORIENT.LANDSCAPE, Mm(297), Mm(210)
    d.save(b)
    _doc(c, "Tercero")
    new, out = _merge(make_ctx, [a, b, c])
    assert (out["name"], out["note"]) == ("documentos-unidos.docx", None)
    assert [p.text for p in new.paragraphs] == ["Primero", "Segundo", "Tercero"]
    assert [round(s.page_width.mm) for s in new.sections] == [216, 297, 216]
    assert [s.start_type for s in new.sections][1:] == [WD_SECTION.NEW_PAGE] * 2
    new, _ = _merge(make_ctx, [a, b, c], empezar="seguido")
    assert [s.start_type for s in new.sections][1:] == [WD_SECTION.CONTINUOUS] * 2


def test_each_document_keeps_its_look(make_ctx, tmp_path):
    """Los dos llaman «Normal» y «Heading 1» a cosas distintas."""
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    first = _doc(a, "Uno", font="Arial", size=10)
    first.add_heading("Título A", 1)
    first.save(a)
    second = _doc(b, "Dos", font="Georgia", size=14)
    second.styles["Heading 1"].font.color.rgb = RGBColor(0xC0, 0, 0)
    second.styles.add_style("Aviso", WD_STYLE_TYPE.PARAGRAPH).font.bold = True
    second.add_heading("Título B", 1)
    second.add_paragraph("Ojo", style="Aviso")
    second.save(b)
    new, _ = _merge(make_ctx, [a, b])
    one, title_a, two, title_b, notice = new.paragraphs
    assert (one.style.font.name, one.style.font.size.pt) == ("Arial", 10)
    assert (two.style.name, two.style.font.name, two.style.font.size.pt) == ("Normal (2)", "Georgia", 14)
    assert title_a.style.font.color.rgb != title_b.style.font.color.rgb == RGBColor(0xC0, 0, 0)
    assert title_b.style.base_style.name == "Normal (2)"
    assert (notice.style.name, notice.style.font.bold) == ("Aviso", True)  # si el nombre está libre, no se toca
    new, _ = _merge(make_ctx, [a, b], estilos="primero")
    assert [p.style.name for p in new.paragraphs] == ["Normal", "Heading 1", "Normal", "Heading 1", "Aviso"]
    assert new.paragraphs[2].style.font.name == "Arial"


def test_defaults_of_the_document_travel_in_its_styles(make_ctx, tmp_path):
    """La letra y el tamaño pueden no estar en ningún estilo, sino en los valores del documento, y venir del tema."""
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    _doc(a, "Uno")
    d = _doc(b, "Dos")
    defaults = d.styles.element.find(qn("w:docDefaults")).find(f".//{qn('w:rPr')}")
    fonts = defaults.find(qn("w:rFonts"))
    for name in list(fonts.attrib):
        del fonts.attrib[name]
    fonts.set(qn("w:ascii"), "Verdana")
    size = defaults.find(qn("w:sz"))
    size.set(qn("w:val"), "30")
    d.save(b)
    new, _ = _merge(make_ctx, [a, b])
    style = new.paragraphs[1].style
    assert (style.font.name, style.font.size.pt) == ("Verdana", 15)
    assert [e.tag.split("}")[1] for e in style.element.rPr] == ["rFonts", "sz"]  # solo lo que cambia, y en su orden: si no, Word lo da por roto


def test_the_defaults_of_the_first_do_not_leak(make_ctx, tmp_path):
    """El primero deja aire entre párrafos y usa letra de 15 puntos para todo; el segundo no dice nada de eso."""
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    d = _doc(a, "Uno")
    defaults = d.styles.element.find(qn("w:docDefaults"))
    defaults.find(f".//{qn('w:rPr')}").find(qn("w:sz")).set(qn("w:val"), "30")
    spacing = defaults.find(f"{qn('w:pPrDefault')}/{qn('w:pPr')}/{qn('w:spacing')}")
    spacing.set(qn("w:after"), "400")
    d.save(a)
    d = _doc(b, "Dos")
    defaults = d.styles.element.find(qn("w:docDefaults"))
    for e in list(defaults):
        defaults.remove(e)
    d.save(b)
    new, _ = _merge(make_ctx, [a, b])
    style = new.paragraphs[1].style
    assert (style.font.size.pt, style.font.name) == (10, "Times New Roman")
    assert (style.paragraph_format.space_after, style.paragraph_format.line_spacing) == (0, 1.0)


def test_a_table_keeps_its_own_spacing(make_ctx, tmp_path):
    """«Tabla con cuadrícula» quita el aire entre párrafos que pone el documento; un estilo de párrafo se lo devolvería."""
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    _doc(a, "Uno")
    d = _doc(b, "Dos")
    d.styles.element.find(f"{qn('w:docDefaults')}/{qn('w:pPrDefault')}/{qn('w:pPr')}/{qn('w:spacing')}").set(qn("w:after"), "400")
    d.add_table(1, 1, style="Table Grid").cell(0, 0).text = "celda"
    d.save(b)
    new, _ = _merge(make_ctx, [a, b])
    assert new.paragraphs[1].style.paragraph_format.space_after.pt == 20
    assert new.tables[0].cell(0, 0).paragraphs[0].paragraph_format.space_after == 0


def test_a_style_without_type_or_identifier(make_ctx, tmp_path):
    """Los informes de SQL Server declaran así el de las celdas vacías: sin él, un informe de 3 páginas salía en 39."""
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    _doc(a, "Uno", font="Arial")
    d = _doc(b, "Dos")
    style = d.styles.add_style("CeldaVacia", WD_STYLE_TYPE.PARAGRAPH)
    style.font.size = Pt(1)
    d.add_paragraph("", style="CeldaVacia")
    for name in ("type", "styleId", "customStyle"):
        style.element.attrib.pop(qn(f"w:{name}"), None)
    d.save(b)
    new, _ = _merge(make_ctx, [a, b])
    assert (new.paragraphs[-1].style.name, new.paragraphs[-1].style.font.size.pt) == ("CeldaVacia", 1)


def test_a_first_document_without_styles(make_ctx, tmp_path):
    """Sin estilos propios, el «Normal» del segundo pasaría a ser también el suyo."""
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    d = _doc(a, "Uno")
    for e in list(d.styles.element):
        d.styles.element.remove(e)
    d.save(a)
    _doc(b, "Dos", font="Georgia", size=20)
    new, _ = _merge(make_ctx, [a, b])
    assert [(p.style.name, p.style.font.name) for p in new.paragraphs] == [("Normal", None), ("Normal (2)", "Georgia")]


def test_equal_documents_share_everything(make_ctx, tmp_path):
    a = tmp_path / "a.docx"
    _doc(a, "Uno").save(a)
    b = tmp_path / "b.docx"
    shutil.copyfile(a, b)
    new, _ = _merge(make_ctx, [a, b, a])
    assert not [s.name for s in new.styles if "(" in s.name]
    assert {p.style.name for p in new.paragraphs} == {"Normal"}


def test_two_documents_like_each_other_but_not_like_the_first(make_ctx, tmp_path):
    a, b, c = tmp_path / "a.docx", tmp_path / "b.docx", tmp_path / "c.docx"
    _doc(a, "Uno", font="Arial")
    _doc(b, "Dos", font="Georgia")
    _doc(c, "Tres", font="Georgia")
    new, _ = _merge(make_ctx, [a, b, c])
    assert [p.style.name for p in new.paragraphs] == ["Normal", "Normal (2)", "Normal (2)"]


def test_numbered_lists_start_again_in_each_document(make_ctx, tmp_path):
    paths = []
    for name in "ab":
        d = docx.Document()
        for n in range(3):
            d.add_paragraph(f"{name}{n}", style="List Number")
        d.save(tmp_path / f"{name}.docx")
        paths.append(tmp_path / f"{name}.docx")
    new, out = _merge(make_ctx, paths)

    def number(p):
        ppr = p.style.element.pPr
        return ppr.numPr.numId.val if ppr is not None and ppr.numPr is not None else None

    assert number(new.paragraphs[0]) != number(new.paragraphs[3]) is not None
    root = new.part.numbering_part.element
    ids = [e.get(qn("w:numId")) for e in root.findall(qn("w:num"))]
    abstracts = [e.get(qn("w:abstractNumId")) for e in root.findall(qn("w:abstractNum"))]
    assert len(ids) == len(set(ids)) and len(abstracts) == len(set(abstracts))
    marks = re.findall(r'<w:nsid w:val="(\w+)"', _xml(out, "word/numbering.xml"))
    assert len(marks) == len(set(marks))  # con la misma marca, Word sigue la cuenta de la otra lista
    kinds = [e.tag for e in root]
    assert kinds == sorted(kinds, key=[qn("w:numPicBullet"), qn("w:abstractNum"), qn("w:num")].index)


def test_lists_start_again_even_with_the_look_of_the_first(make_ctx, tmp_path):
    paths = []
    for name in "abc":
        d = docx.Document()
        d.add_paragraph(f"{name}1", style="List Number")
        d.add_paragraph(f"{name} punto", style="List Bullet")
        d.save(tmp_path / f"{name}.docx")
        paths.append(tmp_path / f"{name}.docx")
    new, out = _merge(make_ctx, paths, estilos="primero")
    assert [p.style.name for p in new.paragraphs] == ["List Number", "List Bullet", "List Number (2)", "List Bullet", "List Number (3)", "List Bullet"]
    second = new.paragraphs[2].style
    assert second.base_style.name == "List Number"
    number = second.element.pPr.numPr.numId.val
    xml = _xml(out, "word/numbering.xml")
    assert '<w:startOverride w:val="1"/>' in re.search(rf'<w:num w:numId="{number}".*?</w:num>', xml, re.S)[0]


def test_headers_do_not_leak_into_the_next_document(make_ctx, tmp_path):
    a, b, c = tmp_path / "a.docx", tmp_path / "b.docx", tmp_path / "c.docx"
    _doc(a, "Uno", header="Cabecera A")
    _doc(b, "Dos")
    _doc(c, "Tres", header="Cabecera C")
    new, _ = _merge(make_ctx, [a, b, c])
    assert [s.header.paragraphs[0].text for s in new.sections] == ["Cabecera A", "", "Cabecera C"]
    assert not new.sections[1].header.is_linked_to_previous


def test_even_pages_of_a_document_that_had_no_difference(make_ctx, tmp_path):
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    _doc(a, "Uno", header="Todas las páginas")
    d = _doc(b, "Dos", header="Impares")
    d.settings.odd_and_even_pages_header_footer = True
    d.sections[0].even_page_header.paragraphs[0].text = "Pares"
    d.save(b)
    new, _ = _merge(make_ctx, [a, b])
    assert new.settings.odd_and_even_pages_header_footer
    assert [(s.header.paragraphs[0].text, s.even_page_header.paragraphs[0].text) for s in new.sections] == [
        ("Todas las páginas", "Todas las páginas"), ("Impares", "Pares")]


def test_page_numbers(make_ctx, tmp_path):
    paths = []
    for name in "ab":
        d = _doc(tmp_path / f"{name}.docx", name)
        foot = d.sections[0].footer.paragraphs[0]
        _field(foot, " PAGE ")
        _field(foot, " NUMPAGES ")
        start = OxmlElement("w:pgNumType")
        start.set(qn("w:start"), "5" if name == "b" else "1")
        d.sections[0]._sectPr.append(start)
        d.save(tmp_path / f"{name}.docx")
        paths.append(tmp_path / f"{name}.docx")

    def look(new):
        starts = [s._sectPr.find(qn("w:pgNumType")) for s in new.sections]
        return [s.get(qn("w:start")) for s in starts], [re.findall(r"[A-Z]{4,}", s.footer.paragraphs[0]._p.xml) for s in new.sections]

    new, _ = _merge(make_ctx, paths)
    starts, fields = look(new)
    assert starts == ["1", None] and all("NUMPAGES" in f for f in fields)
    new, _ = _merge(make_ctx, paths, numeracion="propia")
    starts, fields = look(new)
    assert starts == ["1", "5"] and all("SECTIONPAGES" in f and "NUMPAGES" not in f for f in fields)


def _with_notes(path: Path, note: str) -> Path:
    """Un documento con una nota al pie, que python-docx no sabe hacer."""
    d = _doc(path, "Texto con nota")
    ref = OxmlElement("w:footnoteReference")
    ref.set(qn("w:id"), "2")
    d.paragraphs[0].add_run()._r.append(ref)
    d.save(path)
    notes = (f'<w:footnotes xmlns:w="{W}"><w:footnote w:type="separator" w:id="0"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
             '<w:footnote w:type="continuationSeparator" w:id="1"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>'
             f'<w:footnote w:id="2"><w:p><w:r><w:footnoteRef/></w:r><w:r><w:t>{note}</w:t></w:r></w:p></w:footnote></w:footnotes>')
    raw = io.BytesIO(path.read_bytes())
    with zipfile.ZipFile(raw) as old, zipfile.ZipFile(path, "w") as new:
        for name in old.namelist():
            data = old.read(name).decode("utf-8", "surrogateescape")
            if name == "[Content_Types].xml":
                data = data.replace("</Types>", '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.'
                                                'wordprocessingml.footnotes+xml"/></Types>')
            elif name == "word/_rels/document.xml.rels":
                data = data.replace("</Relationships>", f'<Relationship Id="rId77" Type="{REL}/footnotes" Target="footnotes.xml"/></Relationships>')
            new.writestr(name, data.encode("utf-8", "surrogateescape"))
        new.writestr("word/footnotes.xml", notes)
    return path


@pytest.mark.parametrize("first_has", [True, False])
def test_footnotes_go_with_their_text(make_ctx, tmp_path, first_has):
    a = _with_notes(tmp_path / "a.docx", "Nota de A") if first_has else tmp_path / "a.docx"
    if not first_has:
        _doc(a, "Sin notas")
    b = _with_notes(tmp_path / "b.docx", "Nota de B")
    new, out = _merge(make_ctx, [a, b])
    notes = {i: re.sub("<[^>]+>", "", body) for i, body in re.findall(r'<w:footnote (?:[^>]*)w:id="(\d+)"[^>]*>(.*?)</w:footnote>', _xml(out, "word/footnotes.xml"), re.S)}
    refs = re.findall(r'<w:footnoteReference w:id="(\d+)"', new.element.xml)
    assert [notes[r] for r in refs] == (["Nota de A"] if first_has else []) + ["Nota de B"]
    assert _xml(out, "word/footnotes.xml").count("<w:separator/>") == 1


def test_bookmarks_with_the_same_name(make_ctx, tmp_path):
    paths = []
    for name in "ab":
        d = _doc(tmp_path / f"{name}.docx", f"Capítulo {name}")
        for tag in ("bookmarkStart", "bookmarkEnd"):
            e = OxmlElement(f"w:{tag}")
            e.set(qn("w:id"), "0")
            if tag == "bookmarkStart":
                e.set(qn("w:name"), "_Toc1")
            d.paragraphs[0]._p.append(e)
        _field(d.add_paragraph("Página "), " PAGEREF _Toc1 \\h ")
        d.save(tmp_path / f"{name}.docx")
        paths.append(tmp_path / f"{name}.docx")
    new, _ = _merge(make_ctx, paths)
    xml = new.element.xml
    assert re.findall(r'w:name="(\w+)"', xml) == ["_Toc1", "_Toc1_d2"]
    assert re.findall(r"PAGEREF (\w+)", xml) == ["_Toc1", "_Toc1_d2"]
    assert len(set(re.findall(r'<w:bookmarkStart w:id="(\d+)"', xml))) == 2


def test_pictures_are_kept_and_not_repeated(make_ctx, tmp_path):
    logo, photo = io.BytesIO(), io.BytesIO()
    Image.new("RGB", (40, 20), "red").save(logo, "PNG")
    Image.new("RGB", (40, 20), "blue").save(photo, "PNG")
    paths = []
    for name, extra in (("a", None), ("b", photo)):
        d = _doc(tmp_path / f"{name}.docx", name)
        d.sections[0].header.paragraphs[0].add_run().add_picture(io.BytesIO(logo.getvalue()))
        if extra:
            d.add_picture(io.BytesIO(extra.getvalue()))
        d.save(tmp_path / f"{name}.docx")
        paths.append(tmp_path / f"{name}.docx")
    new, out = _merge(make_ctx, paths)
    with zipfile.ZipFile(out["path"]) as zf:
        images = [zf.read(n) for n in zf.namelist() if "/media/" in n]
        assert len(zf.namelist()) == len(set(zf.namelist()))
    assert sorted(images) == sorted([logo.getvalue(), photo.getvalue()])
    for section in new.sections:
        rid = re.search(r'r:embed="(\w+)"', section.header.paragraphs[0]._p.xml)[1]
        assert section.header.part.related_parts[rid].blob == logo.getvalue()
    rid = re.search(r'r:embed="(\w+)"', new.paragraphs[-1]._p.xml)[1]
    assert new.part.related_parts[rid].blob == photo.getvalue()


def test_a_document_that_ends_in_a_table(make_ctx, tmp_path):
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    d = _doc(a, "Uno")
    d.add_table(1, 1).cell(0, 0).text = "celda"
    d.save(a)
    _doc(b, "Dos")
    new, _ = _merge(make_ctx, [a, b])
    assert len(new.sections) == 2 and new.tables[0].cell(0, 0).text == "celda"
    closing = new.paragraphs[1]
    assert closing.text == "" and closing.paragraph_format.line_spacing.pt == 1  # el párrafo que hace falta no salta de página


def test_the_last_one_ends_in_a_table_without_a_paragraph(make_ctx, tmp_path):
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    _doc(a, "Uno")
    d = _doc(b)
    d.add_table(1, 1).cell(0, 0).text = "celda"
    d.save(b)
    new, _ = _merge(make_ctx, [a, b])
    assert [e.tag.split("}")[1] for e in new.element.body] == ["p", "tbl", "p", "sectPr"]


def test_font_tables_are_merged(make_ctx, tmp_path):
    """Con qué cambiar una letra que falta está en la tabla de letras de cada documento."""
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    _doc(a, "Uno")
    _doc(b, "Dos")
    with zipfile.ZipFile(io.BytesIO(b.read_bytes())) as old, zipfile.ZipFile(b, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "word/fontTable.xml":
                data = data.replace(b"</w:fonts>", b'<w:font w:name="Letra Rara"><w:altName w:val="Georgia"/><w:family w:val="roman"/></w:font></w:fonts>')
            new.writestr(name, data)
    _, out = _merge(make_ctx, [a, b])
    names = re.findall(r'<w:font w:name="([^"]+)"', _xml(out, "word/fontTable.xml"))
    assert "Letra Rara" in names and len(names) == len(set(names))


def test_what_cannot_be_merged(make_ctx, tmp_path, monkeypatch):
    a, b = tmp_path / "a.docx", tmp_path / "rota ñ.docx"
    _doc(a, "Uno")
    with pytest.raises(ToolError) as e:
        run("unir-word", make_ctx("unir-word", [a]))
    assert (e.value.code, e.value.detail) == (ErrorCode.INVALID_OPTIONS, "merge_one")
    with zipfile.ZipFile(a) as old, zipfile.ZipFile(b, "w") as new:
        for name in old.namelist():
            new.writestr(name, b"<roto" if name == "word/styles.xml" else old.read(name))
    with pytest.raises(ToolError) as e:
        run("unir-word", make_ctx("unir-word", [a, b]))
    assert e.value.code == ErrorCode.CORRUPT_FILE and "rota ñ.docx" in e.value.detail
    monkeypatch.setattr("tools.office.unir_word.MAX_XML", 1000)
    with pytest.raises(ToolError) as e:
        run("unir-word", make_ctx("unir-word", [a, a]))
    assert (e.value.code, e.value.detail) == (ErrorCode.LIMIT_EXCEEDED, "merge_text")


@needs_lo
def test_other_formats_and_the_result_opens(make_ctx, tmp_path):
    """Un DOC, un ODT y un RTF con un DOCX; y LibreOffice pinta el resultado con las páginas de todos."""
    from pypdf import PdfReader

    def office(src: Path, ext: str) -> Path:
        subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path / 'perfil'}", "--headless", "--convert-to", ext, "--outdir",
                        str(tmp_path / ext), str(src)], check=True, capture_output=True, timeout=180)
        return tmp_path / ext / f"{src.stem}.{ext}"

    paths = [tmp_path / "uno.docx"]
    _doc(paths[0], "Texto uno")
    for name, ext in (("dos", "doc"), ("tres", "odt"), ("cuatro", "rtf")):
        _doc(tmp_path / f"{name}.docx", f"Texto {name}", header=f"Cabecera {name}")
        paths.append(office(tmp_path / f"{name}.docx", ext))
    new, out = _merge(make_ctx, paths)
    assert [p.text for p in new.paragraphs if p.text] == ["Texto uno", "Texto dos", "Texto tres", "Texto cuatro"]
    pages = [p.extract_text().split() for p in PdfReader(office(Path(out["path"]), "pdf")).pages]
    assert pages == [["Texto", "uno"], ["Cabecera", "dos", "Texto", "dos"], ["Cabecera", "tres", "Texto", "tres"], ["Cabecera", "cuatro", "Texto", "cuatro"]]
