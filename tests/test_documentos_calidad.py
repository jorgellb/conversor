"""Que el resultado de pandoc sirva con documentos de verdad: contratos y trabajos de Word, README, Notion y Obsidian."""
from __future__ import annotations

import io
import re
import socket
import zipfile
from pathlib import Path

import pytest

from core.settings import get_settings
from contexto import make_ctx, run  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not Path(get_settings().PANDOC_BIN).is_file(), reason="sin pandoc (infra/pandoc/fetch.sh)")

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
HOST = socket.gethostname()


def _level(n: int, fmt: str, text: str, style: str = "") -> str:
    link = f'<w:pStyle w:val="{style}"/>' if style else ""
    return (f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/>{link}<w:lvlText w:val="{text}"/>'
            f'<w:pPr><w:ind w:left="{360 * (n + 1)}" w:hanging="360"/></w:pPr></w:lvl>')


def _run(xml: str):
    from docx.oxml import parse_xml

    return parse_xml(xml.replace("<w:r>", f"<w:r {W}>", 1) if xml.startswith("<w:r>") else xml)


def _word(tmp_path: Path, name: str = "contrato.docx") -> Path:
    """Un contrato como los de Word: título, títulos y cláusulas con numeración automática, índice, enlaces subrayados…"""
    import docx
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn
    from docx.shared import Mm

    d = docx.Document()
    section = d.sections[0]
    section.page_width, section.page_height, section.left_margin = Mm(210), Mm(148), Mm(12)
    d.styles.element.find(".//" + qn("w:lang")).set(qn("w:val"), "es-ES")
    numbering = d.part.numbering_part.element
    abstracts = [
        parse_xml(f'<w:abstractNum {W} w:abstractNumId="80"><w:multiLevelType w:val="multilevel"/>'
                  f'{_level(0, "decimal", "%1.", "Heading1")}{_level(1, "decimal", "%1.%2.", "Heading2")}</w:abstractNum>'),
        parse_xml(f'<w:abstractNum {W} w:abstractNumId="81">{_level(0, "decimal", "CLÁUSULA %1.-")}</w:abstractNum>'),
    ]
    first = numbering.find(qn("w:num"))
    for a in abstracts:
        first.addprevious(a)
    for i in (80, 81):
        numbering.append(parse_xml(f'<w:num {W} w:numId="{i}"><w:abstractNumId w:val="{i}"/></w:num>'))
    for style, level in (("Heading 1", 0), ("Heading 2", 1)):
        d.styles[style].element.get_or_add_pPr().append(
            parse_xml(f'<w:numPr {W}><w:ilvl w:val="{level}"/><w:numId w:val="80"/></w:numPr>'))

    d.add_paragraph("Contrato de arrendamiento", style="Title")
    toc = d.add_paragraph()
    for xml in ("<w:r><w:t>Renta</w:t></w:r>", "<w:r><w:tab/></w:r>", '<w:r><w:fldChar w:fldCharType="begin"/></w:r>',
                "<w:r><w:instrText> PAGEREF _Toc1 \\h </w:instrText></w:r>", '<w:r><w:fldChar w:fldCharType="separate"/></w:r>',
                "<w:r><w:t>77</w:t></w:r>", '<w:r><w:fldChar w:fldCharType="end"/></w:r>'):
        toc._p.append(_run(xml))
    d.add_heading("Objeto", 1)
    d.add_heading("Vivienda", 2)
    d.add_paragraph("Sita en Cádiz.")
    d.add_heading("Anejos", 2)
    d.add_heading("Renta", 1)
    d.add_paragraph("Se paga según el apartado 1.2 — «sin demora».")
    for text in ("Duración de un año.", "Fianza de un mes."):
        d.add_paragraph(text)._p.get_or_add_pPr().append(
            parse_xml(f'<w:numPr {W}><w:ilvl w:val="0"/><w:numId w:val="81"/></w:numPr>'))
    for text in ("uno", "dos"):
        d.add_paragraph(text, style="List Bullet")
    d.add_paragraph("☐ Firmar")
    d.add_paragraph("☒ Leer")
    link = d.add_paragraph("Más en ")
    rid = d.part.relate_to("https://ejemplo.com/ayuda", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True)
    link._p.append(parse_xml(f'<w:hyperlink {W} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="{rid}">'
                             '<w:r><w:rPr><w:u w:val="single"/></w:rPr><w:t>nuestra web</w:t></w:r></w:hyperlink>'))
    link._p.append(_run("<w:r><w:rPr><w:vanish/></w:rPr><w:t>TEXTO OCULTO</w:t></w:r>"))
    link._p.append(_run('<w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>resaltado</w:t></w:r>'))
    code = d.add_paragraph().add_run("npm install")
    code.font.name = "Courier New"
    path = tmp_path / name
    d.save(path)
    return path


def _part(path: str | Path, name: str = "word/document.xml") -> str:
    with zipfile.ZipFile(path) as zf:
        return zf.read(name).decode()


def _markdown(make_ctx, src: Path, **options) -> str:
    return Path(run("docx-a-markdown", make_ctx("docx-a-markdown", [src], options))[0]["path"]).read_text(encoding="utf-8")


def test_docx_to_markdown_keeps_the_title_and_the_automatic_numbers(make_ctx, tmp_path):
    md = _markdown(make_ctx, _word(tmp_path))
    assert md.startswith("# Contrato de arrendamiento\n")
    assert re.findall(r"^#.*", md, re.M)[1:] == ["# 1. Objeto", "## 1.1. Vivienda", "## 1.2. Anejos", "# 2. Renta"]
    assert "\nCLÁUSULA 1.- Duración de un año.\n" in md and "\nCLÁUSULA 2.- Fianza de un mes.\n" in md


def test_docx_to_markdown_is_clean(make_ctx, tmp_path):
    md = _markdown(make_ctx, _word(tmp_path))
    assert "[nuestra web](https://ejemplo.com/ayuda)" in md  # sin <u> dentro del enlace
    assert "- uno\n- dos\n" in md  # lista compacta
    assert "- [ ] Firmar\n- [x] Leer\n" in md
    assert "<mark>resaltado</mark>" in md
    assert "77" not in md and "TEXTO OCULTO" not in md
    assert "    npm install" in md


@pytest.mark.parametrize("sabor", ["commonmark", "markdown"])
def test_docx_to_markdown_other_flavours_keep_dashes_and_quotes(make_ctx, tmp_path, sabor):
    md = _markdown(make_ctx, _word(tmp_path), sabor=sabor)
    assert "apartado 1.2 — «sin demora»." in md
    if sabor == "commonmark":
        assert "<mark>resaltado</mark>" in md and "{." not in md


def test_docx_charts_are_not_lost_in_silence(make_ctx, tmp_path):
    import docx
    from docx.oxml import parse_xml

    d = docx.Document()
    d.add_paragraph("Ventas")._p.append(parse_xml(
        f'<w:r {W}><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        '<wp:extent cx="100" cy="100"/><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
        '<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"/></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'))
    d.save(tmp_path / "ventas.docx")
    for tool in ("docx-a-markdown", "docx-a-html", "docx-a-odt"):
        out = run(tool, make_ctx(tool, [tmp_path / "ventas.docx"]))
        assert "1 gráfico(s) o diagrama(s) de Word" in out[0]["note"], tool


def test_docx_to_html_says_its_language_and_keeps_the_numbers(make_ctx, tmp_path):
    html = Path(run("docx-a-html", make_ctx("docx-a-html", [_word(tmp_path)]))[0]["path"]).read_text(encoding="utf-8")
    assert re.search(r'<html[^>]* lang="es-ES"', html)
    assert "1.2. Anejos</h2>" in html and "CLÁUSULA 2.- Fianza" in html
    assert "TEXTO OCULTO" not in html


def test_paper_margins_and_language_survive_docx_to_odt_and_back(make_ctx, tmp_path):
    """Un A5 apaisado con margen de 12 mm: salía en carta de Estados Unidos y con el texto declarado en inglés."""
    odt = tmp_path / "vuelta.odt"
    odt.write_bytes(Path(run("docx-a-odt", make_ctx("docx-a-odt", [_word(tmp_path)]))[0]["path"]).read_bytes())
    layout = re.search(r"<style:page-layout-properties[^>]*>", _part(odt, "styles.xml"))[0]
    assert 'fo:page-width="8.26' in layout and 'fo:page-height="5.82' in layout and 'fo:margin-left="0.47' in layout
    assert 'style:print-orientation="landscape"' in layout
    assert 'fo:language="es"' in _part(odt, "styles.xml")

    back = run("odt-a-docx", make_ctx("odt-a-docx", [odt]))[0]["path"]
    size = re.search(r"<w:pgSz[^>]*>", _part(back))[0]
    assert abs(int(re.search(r'w:w="(\d+)"', size)[1]) - 11906) < 3 and abs(int(re.search(r'w:h="(\d+)"', size)[1]) - 8391) < 3
    assert 'w:orient="landscape"' in size
    assert abs(int(re.search(r'<w:pgMar[^>]*w:left="(\d+)"', _part(back))[1]) - 680) < 3
    assert 'w:lang w:val="es-ES"' in _part(back, "word/styles.xml")


def test_docx_without_paper_becomes_a4(make_ctx, tmp_path):
    import docx

    d = docx.Document()
    d.add_paragraph("Hola")
    section = d.sections[0]._sectPr
    section.remove(section.pgSz)
    section.remove(section.pgMar)
    d.save(tmp_path / "sin.docx")
    odt = run("docx-a-odt", make_ctx("docx-a-odt", [tmp_path / "sin.docx"]))[0]["path"]
    assert 'fo:page-width="8.2681in"' in _part(odt, "styles.xml") and 'fo:page-height="11.6931in"' in _part(odt, "styles.xml")


SPANISH = "# Guía\n\nEsta es la guía de uso del programa para los equipos que lo instalan por primera vez con el instalador de la web.\n\n## Pasos\n\nSe instala.\n"
ENGLISH = "# Guide\n\nThis is the guide to the program and how to install it with the installer, for the teams that use it.\n\n## Steps\n\nInstall it.\n"


@pytest.mark.parametrize("tool,name,wrap", [("markdown-a-docx", "guia.md", str),
                                            ("html-a-docx", "guia.html", lambda t: "".join(f"<p>{p}</p>" for p in t.split("\n\n")))])
@pytest.mark.parametrize("text,lang", [(SPANISH, "es-ES"), (ENGLISH, "en-US")])
def test_generated_docx_is_a4_and_in_the_language_of_the_text(make_ctx, tmp_path, tool, name, wrap, text, lang):
    src = tmp_path / name
    src.write_text(wrap(text), encoding="utf-8")
    out = run(tool, make_ctx(tool, [src]))[0]["path"]
    assert '<w:pgSz w:w="11906" w:h="16838"' in _part(out) and "<w:pgMar" in _part(out)
    assert f'<w:lang w:val="{lang}"' in _part(out, "word/styles.xml")


def test_docx_index_is_written_and_in_spanish(make_ctx, tmp_path):
    """Word rellena el índice al abrirlo; LibreOffice, Google Docs o el móvil lo enseñaban vacío."""
    import docx

    src = tmp_path / "guia.md"
    src.write_text(SPANISH, encoding="utf-8")
    out = run("markdown-a-docx", make_ctx("markdown-a-docx", [src], {"indice": True, "numerar": True}))[0]["path"]
    xml = _part(out)
    assert "Índice</w:t>" in xml and "Table of Contents</w:t>" not in xml
    entries = re.findall(r'<w:pStyle w:val="TOC(\d)" ?/>.*?</w:p>', xml)
    assert entries == ["1", "2"]
    assert re.search(r'w:instrText[^>]*>TOC .*<w:hyperlink w:anchor="[^"]+"><w:r><w:t xml:space="preserve">1.1 Pasos</w:t>', xml, re.S)
    assert xml.count('w:fldCharType="begin"') == xml.count('w:fldCharType="end"')
    docx.Document(out)


README = """# Proyecto

<p align="center">
  <img src="img/logo.png" width="120" alt="Logo">
</p>

<details>
<summary>¿Es <b>gratis</b>?</summary>

Sí, es **gratis**.

</details>

<aside>
💡 Aviso de **Notion**.

</aside>

<table>
<tr><th>A</th><th colspan="2">Cabecera doble</th></tr>
<tr><td>1</td><td>2</td><td>3</td></tr>
</table>

H<sub>2</sub>O, x<sup>2</sup>, pulsa <kbd>Ctrl</kbd>, <mark>marcado</mark> y ==resaltado==, con <a href="https://ejemplo.com">enlace</a> y <tu-usuario>.

| a | b |
|---|---|
| uno<br>dos | <ul><li>x</li><li>y</li></ul> |

> [!WARNING]
> Cuidado.

<iframe src="/etc/hostname"></iframe>

[[Otra nota]], [[Nota|alias]] y ![[captura.png|50]]
"""


def test_html_and_obsidian_syntax_in_markdown_reach_word(make_ctx, tmp_path):
    import docx
    from PIL import Image

    png = io.BytesIO()
    Image.new("RGB", (60, 40), "red").save(png, "PNG")
    other = io.BytesIO()
    Image.new("RGB", (60, 40), "blue").save(other, "PNG")
    src = tmp_path / "notas.zip"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("README.md", README)
        zf.writestr("img/logo.png", png.getvalue())
        zf.writestr("adjuntos/captura.png", other.getvalue())  # Obsidian solo escribe el nombre, no la carpeta
    out = run("markdown-a-docx", make_ctx("markdown-a-docx", [src]))[0]
    d = docx.Document(out["path"])
    text = "\n".join(p.text for p in d.paragraphs)
    with zipfile.ZipFile(out["path"]) as zf:
        assert len([n for n in zf.namelist() if n.startswith("word/media/")]) == 2
    for expected in ("¿Es gratis?", "Sí, es gratis.", "💡 Aviso de Notion.", "H2O, x2, pulsa Ctrl, marcado y resaltado, con enlace y <tu-usuario>.",
                     "Advertencia\nCuidado.", "Otra nota, alias y "):
        assert expected in text, expected
    assert "[[" not in text and "==" not in text and "[!" not in text
    assert [[c.text for c in r.cells] for r in d.tables[0].rows] == [["A", "Cabecera doble", "Cabecera doble"], ["1", "2", "3"]]
    assert [c.text for c in d.tables[1].rows[1].cells] == ["uno\ndos", "• x\n• y"]
    xml = _part(out["path"])
    assert 'w:val="subscript"' in xml and 'w:val="superscript"' in xml and "https://ejemplo.com" in _part(out["path"], "word/_rels/document.xml.rels")
    assert HOST not in text  # el HTML de dentro se lee aislado: un <iframe> no trae archivos del servidor
