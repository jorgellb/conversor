"""dividir-word (D-486): cada archivo lleva su texto tal como estaba (números, encabezados, notas) y nada del resto."""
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
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Inches, Pt
from PIL import Image

from core.errors import ErrorCode, ToolError

LO = Path("/usr/lib/libreoffice/program")
needs_lo = pytest.mark.skipif(not (shutil.which("soffice") and any(LO.glob("libswlo.so"))), reason="LibreOffice con Writer no instalado")
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = f'xmlns:w="{W}"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WML = "application/vnd.openxmlformats-officedocument.wordprocessingml"
APP = ('<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Pages>{}</Pages><Words>900</Words>'
       "<Application>Microsoft Office Word</Application></Properties>")


def _split(make_ctx, path: Path, locale: str = "es", **options) -> list[dict]:
    ctx = make_ctx("dividir-word", [path], options)
    ctx.locale = locale
    return run("dividir-word", ctx)


def _files(out: list[dict]) -> list[dict]:
    return [o for o in out if o["name"].endswith(".docx")]


def _texts(out: list[dict]) -> list[list[str]]:
    return [[p.text for p in docx.Document(o["path"]).paragraphs] for o in _files(out)]


def _note(out: list[dict]) -> str:
    return next(o["note"] for o in out if o["note"])


def _error(make_ctx, path: Path, **options) -> str:
    with pytest.raises(ToolError) as e:
        _split(make_ctx, path, **options)
    return e.value.detail


def _xml(out: dict, part: str = "word/document.xml") -> str:
    with zipfile.ZipFile(out["path"]) as zf:
        return zf.read(part).decode()


def _names(out: dict) -> set[str]:
    with zipfile.ZipFile(out["path"]) as zf:
        return set(zf.namelist())


def _all(out: dict) -> str:
    """Todo lo que lleva un archivo, descomprimido."""
    with zipfile.ZipFile(out["path"]) as zf:
        return "\n".join(n + "\n" + zf.read(n).decode(errors="replace") for n in zf.namelist())


def _edit(path: Path, changes: dict | None = None, added: dict[str, str] | None = None) -> None:
    """Cambia partes (con una función) y añade otras."""
    with zipfile.ZipFile(path) as zf:
        parts = {n: zf.read(n) for n in zf.namelist()}
    for part, change in (changes or {}).items():
        parts[part] = change(parts[part].decode()).encode()
    parts |= {n: x.encode() for n, x in (added or {}).items()}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            zf.writestr(name, data)


def _shown(tmp_path: Path, *paths: Path | str) -> list[list[str]]:
    """El texto como se ve, con los números de los títulos y de las listas."""
    folder = tmp_path / "vistos"
    folder.mkdir(exist_ok=True)
    for n, path in enumerate(paths):
        shutil.copyfile(path, folder / f"{n:03}.docx")
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to", "txt:Text (encoded):UTF8", "--outdir", str(folder),
                    *(str(folder / f"{n:03}.docx") for n in range(len(paths)))], check=True, capture_output=True, timeout=180)
    return [[line.strip() for line in (folder / f"{n:03}.txt").read_text("utf-8-sig").splitlines() if line.strip()] for n in range(len(paths))]


def _field(paragraph, code: str, shown: str) -> None:
    for kind in ("begin", None, "separate", "", "end"):
        r = paragraph.add_run()
        if kind:
            e = OxmlElement("w:fldChar")
            e.set(qn("w:fldCharType"), kind)
        else:
            e = OxmlElement("w:instrText" if kind is None else "w:t")
            e.text = f" {code} " if kind is None else shown
        r._r.append(e)


def _bookmark(paragraph, name: str, i: int) -> None:
    for tag in ("start", "end"):
        e = OxmlElement(f"w:bookmark{tag.capitalize()}")
        e.set(qn("w:id"), str(i))
        if tag == "start":
            e.set(qn("w:name"), name)
            paragraph._p.insert(1 if paragraph._p.pPr is not None else 0, e)
        else:
            paragraph._p.append(e)


def _numbered_headings(d, levels: int = 2, start: int = 1) -> None:
    """Los títulos llevan número: «2», «2.1»."""
    root = d.part.numbering_part.element
    levels_xml = "".join(
        f'<w:lvl w:ilvl="{n}"><w:start w:val="{start if n == 0 else 1}"/><w:numFmt w:val="decimal"/><w:pStyle w:val="Heading{n + 1}"/>'
        f'<w:lvlText w:val="{".".join(f"%{k + 1}" for k in range(n + 1))}"/><w:lvlJc w:val="left"/></w:lvl>' for n in range(levels))
    root.insert(0, parse_xml(f'<w:abstractNum {NS} w:abstractNumId="77"><w:multiLevelType w:val="multilevel"/>{levels_xml}</w:abstractNum>'))
    root.append(parse_xml(f'<w:num {NS} w:numId="77"><w:abstractNumId w:val="77"/></w:num>'))
    for n in range(levels):
        pr = d.styles[f"Heading {n + 1}"].element.get_or_add_pPr()
        pr.append(parse_xml(f'<w:numPr {NS}><w:ilvl w:val="{n}"/><w:numId w:val="77"/></w:numPr>'))


def _book(path: Path, front: bool = True, numbered: bool = True):
    d = docx.Document()
    if numbered:
        _numbered_headings(d)
    if front:
        d.add_paragraph("Portada", style="Title")
    for chapter in ("Origen", "Desarrollo", "Final"):
        d.add_heading(chapter, 1)
        d.add_paragraph(f"Entrada de {chapter}")
        for section in ("primera", "segunda"):
            d.add_heading(f"{chapter} {section}", 2)
            d.add_paragraph(f"Texto de {chapter} {section}")
    d.save(path)
    return d


# --- Por títulos ------------------------------------------------------------------------------------------------------


def test_each_chapter_into_its_own_file(make_ctx, tmp_path):
    f = tmp_path / "libro.docx"
    whole = _book(f)
    out = _split(make_ctx, f, modo="titulos")
    assert [o["name"] for o in out] == ["libro-0 inicio.docx", "libro-1 Origen.docx", "libro-2 Desarrollo.docx", "libro-3 Final.docx", "libro-dividido.zip"]
    texts = _texts(out)
    assert [t[0] for t in texts] == ["Portada", "Origen", "Desarrollo", "Final"]
    assert [x for t in texts for x in t] == [p.text for p in whole.paragraphs]
    assert _note(out) == "4 partes, una por cada título."
    names = [o["name"] for o in _files(_split(make_ctx, f, modo="titulos", nivel="2"))]
    assert names[1:5] == ["libro-1 Origen.docx", "libro-2 Origen primera.docx", "libro-3 Origen segunda.docx", "libro-4 Desarrollo.docx"]


def test_a_single_title_is_not_a_chapter(make_ctx, tmp_path):
    """Un informe con un solo «Título 1» arriba y los capítulos en «Título 2»."""
    f = tmp_path / "informe.docx"
    d = docx.Document()
    d.add_heading("Informe anual", 1)
    for x in ("Ventas", "Gastos"):
        d.add_heading(x, 2)
        d.add_paragraph(f"Sobre {x}")
    d.save(f)
    assert _texts(_split(make_ctx, f, modo="titulos")) == [["Informe anual", "Ventas", "Sobre Ventas"], ["Gastos", "Sobre Gastos"]]


@needs_lo
@pytest.mark.parametrize("nivel", ["1", "2"])
def test_chapters_keep_their_number(make_ctx, tmp_path, nivel):
    """El capítulo 2 sigue siendo el 2 en su archivo, y «2.2» sigue siendo «2.2» aunque el 2 esté en otro."""
    f = tmp_path / "libro.docx"
    _book(f)
    whole, *parts = _shown(tmp_path, f, *(o["path"] for o in _files(_split(make_ctx, f, modo="titulos", nivel=nivel))))
    assert "2.2 Desarrollo segunda" in [re.sub(r"\s+", " ", x) for x in whole]
    assert [x for part in parts for x in part] == whole


@needs_lo
def test_a_list_that_starts_again_and_one_that_goes_on(make_ctx, tmp_path):
    """La lista de arriba sigue en el segundo capítulo; en el tercero, otra que comparte su aspecto empieza de nuevo."""
    f = tmp_path / "listas.docx"
    d = docx.Document()
    root = d.part.numbering_part.element
    kind = d.styles["List Number"].element.pPr.numPr.numId.val
    abstract = next(n for n in root.findall(qn("w:num")) if n.numId == kind).abstractNumId.val
    root.append(parse_xml(f'<w:num {NS} w:numId="90"><w:abstractNumId w:val="{abstract}"/><w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>'))
    for chapter, own in (("A", None), ("B", None), ("C", 90), ("D", 90)):
        d.add_heading(chapter, 1)
        for n in range(2):
            p = d.add_paragraph(f"cosa {chapter}{n}", style="List Number")
            if own:
                p._p.get_or_add_pPr().append(parse_xml(f'<w:numPr {NS}><w:ilvl w:val="0"/><w:numId w:val="{own}"/></w:numPr>'))
    d.save(f)
    whole, *parts = _shown(tmp_path, f, *(o["path"] for o in _files(_split(make_ctx, f, modo="titulos"))))
    assert [re.sub(r"\s+", " ", x) for x in whole if "B" in x or "C0" in x or "D1" in x] == ["B", "3. cosa B0", "4. cosa B1", "1. cosa C0", "4. cosa D1"]
    assert [x for part in parts for x in part] == whole


def test_figures_keep_their_number(make_ctx, tmp_path):
    f = tmp_path / "figuras.docx"
    d = docx.Document()
    for chapter, number in (("Uno", 1), ("Dos", 2)):
        d.add_heading(chapter, 1)
        for k in range(2):
            p = d.add_paragraph("Figura ")
            _field(p, "SEQ Figura \\* ARABIC", str(2 * number - 1 + k))
    d.save(f)
    one, two = _files(_split(make_ctx, f, modo="titulos"))
    codes = [re.findall(r"<w:instrText[^>]*>([^<]*)<", _xml(x)) for x in (one, two)]
    assert codes == [[" SEQ Figura \\* ARABIC "] * 2, [" SEQ Figura \\* ARABIC \\r 3 ", " SEQ Figura \\* ARABIC "]]


def test_references_to_what_is_elsewhere_are_left_as_text(make_ctx, tmp_path):
    """Si no, Word pondría «¡Error! No se encuentra el origen de la referencia»."""
    f = tmp_path / "referencias.docx"
    d = docx.Document()
    _bookmark(d.add_heading("Uno", 1), "_Ref1", 5)
    p = d.add_paragraph("Vuelve a ")
    _field(p, "REF _Ref1 \\h", "Uno")
    _bookmark(d.add_heading("Dos", 1), "_Ref2", 6)
    p = d.add_paragraph("Mira ")
    _field(p, "REF _Ref1 \\h", "Uno")
    p.add_run(" en la página ")
    _field(p, "PAGEREF _Ref1 \\h", "7")
    p._p.append(parse_xml(f'<w:hyperlink {NS} w:anchor="_Ref1"><w:r><w:t> (ir)</w:t></w:r></w:hyperlink>'))
    p._p.append(parse_xml(f'<w:hyperlink {NS} w:anchor="_Ref2"><w:r><w:t> (aquí)</w:t></w:r></w:hyperlink>'))
    d.save(f)
    out = _split(make_ctx, f, modo="titulos")
    one, two = _files(out)
    assert "REF _Ref1" in _xml(one) and "instrText" not in _xml(two) and "fldChar" not in _xml(two)
    assert re.findall(r'w:anchor="(\w+)"', _xml(two)) == ["_Ref2"]
    assert "".join(re.findall(r"<w:t[^>]*>([^<]*)<", _xml(two))) == "DosMira Uno en la página 7 (ir) (aquí)"
    assert "1 enlace(s) o referencia(s)" in _note(out)


def test_a_long_index_cut_in_two(make_ctx, tmp_path):
    """El campo del índice empieza en un archivo y acaba en otro: sus líneas se quedan como texto."""
    f = tmp_path / "indice.docx"
    d = docx.Document()
    first, second = d.add_paragraph(), d.add_paragraph()
    _field(first, "TOC \\o", "Línea 1")
    end = first._p[-1]
    first.add_run().add_break(WD_BREAK.PAGE)
    second.add_run("Línea 2")
    second._p.append(end)
    d.save(f)
    out = _files(_split(make_ctx, f, modo="saltos"))
    assert _texts(out) == [["Línea 1"], ["Línea 2"]]
    assert all("fldChar" not in _xml(o) and "instrText" not in _xml(o) for o in out)


# --- Lo que va con cada archivo ---------------------------------------------------------------------------------------


def _picture(colour: str) -> io.BytesIO:
    data = io.BytesIO()
    Image.new("RGB", (40, 30), colour).save(data, "PNG")
    data.seek(0)
    return data


def test_nothing_of_the_other_parts_travels_hidden(make_ctx, tmp_path):
    """Quien recibe el capítulo 2 no puede encontrar dentro las imágenes, las notas ni los comentarios del 1."""
    f = tmp_path / "secreto.docx"
    d = docx.Document()
    for n, colour in (("Uno", "red"), ("Dos", "blue")):
        d.add_heading(n, 1)
        d.add_paragraph(f"Texto {n}").add_run().add_picture(_picture(colour), Inches(1))
    paragraphs = [p for p in d.paragraphs if p.text.startswith("Texto")]
    for i, p in enumerate(paragraphs, 1):
        p.add_run()._r.append(parse_xml(f'<w:footnoteReference {NS} w:id="{i}"/>'))
        p.add_run()._r.append(parse_xml(f'<w:commentReference {NS} w:id="{i}"/>'))
    d.core_properties.comments = ""
    d.save(f)
    note = "".join(f'<w:footnote w:id="{i}"><w:p><w:r><w:t>Nota {x}</w:t></w:r></w:p></w:footnote>' for i, x in ((1, "Uno"), (2, "Dos")))
    line = '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
    said = "".join(f'<w:comment w:id="{i}" w:author="Persona {x}"><w:p><w:r><w:t>Comentario {x}</w:t></w:r></w:p></w:comment>' for i, x in ((1, "Uno"), (2, "Dos")))
    rels = "".join(f'<Relationship Id="rIdX{k}" Type="{REL}/{k}" Target="{k}.xml"/>' for k in ("footnotes", "comments"))
    types = "".join(f'<Override PartName="/word/{k}.xml" ContentType="{WML}.{k}+xml"/>' for k in ("footnotes", "comments"))
    _edit(f, {"word/_rels/document.xml.rels": lambda x: x.replace("</Relationships>", rels + "</Relationships>"),
              "[Content_Types].xml": lambda x: x.replace("</Types>", types + "</Types>")},
          {"word/footnotes.xml": f"<w:footnotes {NS}>{line}{note}</w:footnotes>", "word/comments.xml": f"<w:comments {NS}>{said}</w:comments>"})
    for mine, other, out in zip(("Uno", "Dos"), ("Dos", "Uno"), _files(_split(make_ctx, f, modo="titulos")), strict=True):
        assert sum(n.startswith("word/media/") for n in _names(out)) == 1
        assert f"Nota {mine}" in (inside := _all(out)) and f"Comentario {mine}" in inside and f"Persona {mine}" in inside and "separator" in inside
        assert not re.search(f"(Nota|Comentario|Persona|Texto) {other}", inside)
        assert "docProps/thumbnail.jpeg" not in _names(out)


def test_each_section_keeps_its_header(make_ctx, tmp_path):
    """La sección que toma el encabezado de la anterior ya no la tiene delante."""
    f = tmp_path / "cartas.docx"
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "Ayuntamiento"
    for n in range(1, 4):
        if n > 1:
            d.add_section(WD_SECTION.NEW_PAGE)
        d.add_paragraph(f"Carta {n}")
    d.sections[2].header.is_linked_to_previous = False
    d.sections[2].header.paragraphs[0].text = "Alcaldía"
    d.save(f)
    out = _split(make_ctx, f, modo="secciones")
    assert _texts(out) == [["Carta 1"], ["Carta 2"], ["Carta 3"]]
    documents = [docx.Document(o["path"]) for o in _files(out)]
    assert [x.sections[0].header.paragraphs[0].text for x in documents] == ["Ayuntamiento", "Ayuntamiento", "Alcaldía"]
    assert [len(x.sections) for x in documents] == [1, 1, 1]
    assert _note(out) == "3 secciones, cada una en su archivo."
    assert "Alcaldía" not in _all(_files(out)[0])


def test_the_first_page_and_its_number_are_not_repeated(make_ctx, tmp_path):
    """El segundo capítulo va a mitad de una sección con portada: no es una portada, y su numeración no empieza en 10."""
    f = tmp_path / "portada.docx"
    d = _book(f, front=False, numbered=False)
    section = d.sections[0]
    section.different_first_page_header_footer = True
    section.first_page_header.paragraphs[0].text = "Solo en la portada"
    section.header.paragraphs[0].text = "En las demás"
    section._sectPr.append(parse_xml(f'<w:pgNumType {NS} w:start="10"/>'))
    d.save(f)
    first, second, _ = _files(_split(make_ctx, f, modo="titulos"))
    assert "titlePg" in _xml(first) and 'w:start="10"' in _xml(first)
    assert "titlePg" not in _xml(second) and "w:start" not in _xml(second)
    assert "Solo en la portada" in _all(first) and "Solo en la portada" not in _all(second) and "En las demás" in _all(second)


def test_a_header_with_the_name_of_the_chapter(make_ctx, tmp_path):
    f = tmp_path / "cabecera.docx"
    d = _book(f, front=False, numbered=False)
    _field(d.sections[0].header.paragraphs[0], 'STYLEREF "Heading 1"', "Origen")
    d.save(f)
    out = _files(_split(make_ctx, f, modo="titulos", nivel="2"))
    headers = [next(_xml(o, n) for n in _names(o) if n.startswith("word/header")) for o in out]
    assert ["STYLEREF" in x for x in headers] == [True, False, False] * 3  # los apartados sueltos no tienen de dónde copiarlo
    assert [re.findall(r"<w:t[^>]*>([^<]+)<", x)[0] for x in headers[4:6]] == ["Desarrollo", "Desarrollo"]


# --- Por saltos de página ---------------------------------------------------------------------------------------------


def test_at_every_page_break_without_blank_pages(make_ctx, tmp_path):
    f = tmp_path / "saltos.docx"
    d = docx.Document()
    d.add_paragraph("Uno")
    d.add_page_break()
    d.add_paragraph("Dos")
    d.add_page_break()
    d.add_page_break()
    p = d.add_paragraph("Tres")
    p.add_run().add_break(WD_BREAK.PAGE)
    p.add_run("Cuatro")
    d.add_paragraph("Cinco").paragraph_format.page_break_before = True
    d.save(f)
    out = _split(make_ctx, f, modo="saltos")
    assert _texts(out) == [["Uno"], ["Dos"], ["Tres"], ["Cuatro"], ["Cinco"]]
    assert all('w:type="page"' not in _xml(o) for o in _files(out))
    assert _note(out) == "5 archivos, uno por cada salto de página."


def test_a_control_with_several_paragraphs_is_opened(make_ctx, tmp_path):
    f = tmp_path / "control.docx"
    d = docx.Document()
    d.add_paragraph("Antes")
    inner = "".join(f'<w:p><w:pPr>{"<w:pageBreakBefore/>" if n == 2 else ""}</w:pPr><w:r><w:t>Dentro {n}</w:t></w:r></w:p>' for n in (1, 2))
    d.element.body.insert(1, parse_xml(f"<w:sdt {NS}><w:sdtPr/><w:sdtContent>{inner}</w:sdtContent></w:sdt>"))
    d.save(f)
    assert _texts(_split(make_ctx, f, modo="saltos")) == [["Antes", "Dentro 1"], ["Dentro 2"]]


# --- Por páginas ------------------------------------------------------------------------------------------------------


def _saved_by_word(path: Path, pages: int) -> None:
    _edit(path, {"docProps/app.xml": lambda _: APP.format(pages)})


def _turn(run_) -> None:
    run_._r.insert(0, OxmlElement("w:lastRenderedPageBreak"))


def _three_pages(path: Path) -> None:
    """Como lo guarda Word: el segundo párrafo pasa de la página 1 a la 2, y una fila de la tabla, de la 2 a la 3."""
    d = docx.Document()
    d.add_paragraph("Primero")
    p = d.add_paragraph("Empieza aquí ", style="List Number")
    p.paragraph_format.first_line_indent, p.paragraph_format.space_before = Pt(20), Pt(30)
    _turn(p.add_run("y sigue en la dos"))
    table = d.add_table(rows=3, cols=2)
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for n, row in enumerate(table.rows):
        for k, cell in enumerate(row.cells):
            cell.text = ("Nombre", "Dato")[k] if n == 0 else f"celda {n}{k}"
    _turn(table.cell(2, 0).paragraphs[0].add_run(" partida"))
    d.add_paragraph("Último")
    d.save(path)
    _saved_by_word(path, 3)


def _cells(out: dict) -> list[list[str]]:
    return [[c.text for c in r.cells] for t in docx.Document(out["path"]).tables for r in t.rows]


def test_the_pages_word_wrote_down(make_ctx, tmp_path):
    f = tmp_path / "hoja.docx"
    _three_pages(f)
    out = _split(make_ctx, f, modo="paginas")
    assert [o["name"] for o in _files(out)] == ["hoja-1.docx", "hoja-2.docx", "hoja-3.docx"]
    one, two, three = _files(out)
    assert _texts([one]) == [["Primero", "Empieza aquí "]]
    assert _texts([two])[0][0] == "y sigue en la dos" and _texts([three])[0][-1] == "Último"
    assert _cells(two) == [["Nombre", "Dato"], ["celda 10", "celda 11"], ["celda 20", "celda 21"]]
    assert _cells(three) == [["Nombre", "Dato"], [" partida", ""]]
    rest = docx.Document(two["path"]).paragraphs[0]  # es el mismo párrafo: ni otro número, ni otra sangría, ni otro espacio
    assert rest._p.pPr.numPr.numId.val == 0
    assert (rest.paragraph_format.first_line_indent, rest.paragraph_format.space_before) == (0, 0)
    assert rest.paragraph_format.left_indent == Pt(18)  # el margen que le ponía la lista
    assert _note(out) == "3 páginas en 3 archivos."
    assert not any("conversor" in _all(o) for o in _files(out))
    assert all("<Pages>" not in _xml(o, "docProps/app.xml") for o in _files(out))


def test_ranges_that_share_a_page(make_ctx, tmp_path):
    """Lo que se parte para un archivo y en otro va entero vuelve a ser un párrafo y una fila."""
    f = tmp_path / "hoja.docx"
    _three_pages(f)
    whole = docx.Document(f)
    all_, middle = _files(_split(make_ctx, f, modo="rangos", rangos="1-3, 2"))
    again = docx.Document(all_["path"])
    assert [p.text for p in again.paragraphs] == [p.text for p in whole.paragraphs]
    assert _cells(all_) == [[c.text for c in r.cells] for r in whole.tables[0].rows]
    assert again.paragraphs[1].paragraph_format.space_before == Pt(30)
    assert _texts([middle])[0][0] == "y sigue en la dos"
    assert [o["name"] for o in _files(_split(make_ctx, f, modo="rangos", rangos="2-9, 1"))] == ["hoja-2-3.docx", "hoja-1.docx"]
    assert _error(make_ctx, f, modo="rangos", rangos="").startswith("split_ranges")


def test_a_row_that_moves_whole_is_only_marked_in_its_first_cell(make_ctx, tmp_path):
    f = tmp_path / "filas.docx"
    d = docx.Document()
    table = d.add_table(rows=2, cols=2)
    for n, row in enumerate(table.rows):
        for k, cell in enumerate(row.cells):
            cell.text = f"celda {n}{k}"
    _turn(table.cell(1, 0).paragraphs[0].runs[0])
    d.save(f)
    _saved_by_word(f, 2)
    out = _files(_split(make_ctx, f, modo="paginas"))
    assert [_cells(o) for o in out] == [[["celda 00", "celda 01"]], [["celda 10", "celda 11"]]]
    # El párrafo que va detrás de la tabla no puede pasar solo a otra hoja: es de un punto, y el margen se lo cede.
    was = docx.Document(f).sections[0].bottom_margin
    assert [was - docx.Document(o["path"]).sections[0].bottom_margin for o in out] == [Pt(1)] * 2


@needs_lo
def test_pages_worked_out_by_laying_it_out(make_ctx, tmp_path):
    """Sin las marcas de Word: cada archivo ocupa una página y entre todos llevan el texto entero, sin cortar palabras."""
    pdfium = pytest.importorskip("pypdfium2")
    f = tmp_path / "largo.docx"
    d = docx.Document()
    for n in range(26):
        d.add_paragraph(" ".join(f"palabra{n}x{k}" for k in range(75)), style="List Number" if n % 5 == 4 else None)
    table = d.add_table(rows=1, cols=2)
    for k, cell in enumerate(table.rows[0].cells):
        cell.text = " ".join(f"celda{k}x{i}" for i in range(500))
    d.save(f)
    out = _split(make_ctx, f, modo="paginas")
    parts = _files(out)
    assert len(parts) > 5 and "se ha calculado al maquetarlo" in _note(out)
    folder = tmp_path / "pdf"
    folder.mkdir()
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to", "pdf", "--outdir", str(folder), *(str(o["path"]) for o in parts)],
                   check=True, capture_output=True, timeout=180)
    sizes = []
    for path in folder.glob("*.pdf"):
        pdf = pdfium.PdfDocument(path)
        sizes.append(len(pdf))
        pdf.close()
    assert sizes == [1] * len(parts)
    words = [w for o in parts for w in " ".join(re.findall(r"<w:t[ >][^<]*", _xml(o))).replace('<w:t xml:space="preserve">', "").replace("<w:t>", "").split()]
    assert sorted(words) == sorted([f"palabra{n}x{k}" for n in range(26) for k in range(75)] + [f"celda{k}x{i}" for k in range(2) for i in range(500)])


def test_every_so_many_pages(make_ctx, tmp_path):
    f = tmp_path / "hojas.docx"
    d = docx.Document()
    for n in range(1, 6):
        r = d.add_paragraph().add_run(f"Página {n}")
        if n > 1:
            _turn(r)
    d.save(f)
    _saved_by_word(f, 5)
    out = _split(make_ctx, f, modo="paginas", paginas=2)
    assert [o["name"] for o in _files(out)] == ["hojas-1.docx", "hojas-2.docx", "hojas-3.docx"]
    assert _texts(out) == [["Página 1", "Página 2"], ["Página 3", "Página 4"], ["Página 5"]]


# --- Lo que no se puede -----------------------------------------------------------------------------------------------


def test_nothing_to_split(make_ctx, tmp_path):
    f = tmp_path / "corto.docx"
    d = docx.Document()
    d.save(f)
    assert _error(make_ctx, f, modo="titulos") == "split_no_text"
    d.add_paragraph("Una línea")
    d.save(f)
    _saved_by_word(f, 1)
    assert {modo: _error(make_ctx, f, modo=modo) for modo in ("titulos", "saltos", "secciones", "paginas")} == {
        "titulos": "split_no_headings", "saltos": "split_no_breaks", "secciones": "split_one_section", "paginas": "split_one_page"}
    d.add_heading("Solo uno", 1)
    d.paragraphs[0]._p.getparent().remove(d.paragraphs[0]._p)
    d.save(f)
    assert _error(make_ctx, f, modo="titulos") == "split_few_headings"


def test_too_big(make_ctx, tmp_path, monkeypatch):
    f = tmp_path / "libro.docx"
    _book(f)
    monkeypatch.setattr("tools.office.dividir_word.MAX_XML", 1000)
    with pytest.raises(ToolError) as e:
        _split(make_ctx, f, modo="titulos")
    assert (e.value.code, e.value.detail) == (ErrorCode.LIMIT_EXCEEDED, "split_big")


def test_english(make_ctx, tmp_path):
    f = tmp_path / "book.docx"
    _book(f)
    out = _split(make_ctx, f, locale="en", modo="titulos")
    assert out[0]["name"] == "book-0 beginning.docx" and _note(out) == "4 parts, one for each heading."


@needs_lo
@pytest.mark.parametrize("ext", ["doc", "odt", "rtf"])
def test_other_formats(make_ctx, tmp_path, ext):
    f = tmp_path / "libro.docx"
    _book(f)
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to", ext, "--outdir", str(tmp_path), str(f)],
                   check=True, capture_output=True, timeout=120)
    out = _split(make_ctx, tmp_path / f"libro.{ext}", modo="titulos")
    assert [t[0] for t in _texts(out)] == ["Portada", "Origen", "Desarrollo", "Final"]
