"""markdown-a-pdf, html-a-pdf y txt-a-pdf con lo que se sube de verdad: README, notas de Obsidian, respuestas de una IA,
páginas guardadas desde el navegador y listados de MS-DOS."""
from __future__ import annotations

import io
import re
import xml.dom.minidom
import zipfile

import pytest
import respx
from httpx import Response

from core.settings import get_settings
from contexto import make_ctx, run  # noqa: F401 - fixture compartida
from test_chromium_tools import _parts


def _md(text: str, **kw) -> str:
    from tools.office.chromium_a_pdf import render_markdown

    return render_markdown(text, **kw).decode()


@pytest.fixture()
def gotenberg(fixtures_dir):
    with respx.mock:
        yield respx.post(f"{get_settings().GOTENBERG_URL.rstrip('/')}/forms/chromium/convert/html").mock(
            return_value=Response(200, content=(fixtures_dir / "texto.pdf").read_bytes()))


# --- Markdown -----------------------------------------------------------------------------------------------------


def test_yaml_header_becomes_a_title_instead_of_huge_text():
    page = _md("---\ntitle: Apuntes de cálculo\nauthor: Ana Núñez\ntags: [mates]\n---\n\nTexto.\n", title="archivo")
    assert "<title>Apuntes de cálculo</title>" in page and "<h1>Apuntes de cálculo</h1>" in page and "Ana Núñez" in page
    assert "tags" not in page.split("<body>")[1]
    own = _md("---\ntitle: Otro\n---\n# El mío\n")
    assert own.count("<h1") == 1 and "El mío" in own
    # Dos rayas con texto normal en medio no son una cabecera: no se pierde nada.
    assert "Hola a todos" in _md("---\nHola a todos\n\nMás texto\n\n---\nfin")


def test_footnotes_alerts_details_and_links():
    page = _md("## Índice\n\n- [Preguntas](#preguntas-frecuentes)\n\nTexto[^1].\n\n[^1]: La nota.\n\n> [!NOTE]\n> Un aviso.\n\n"
               "> [!warning] Ojo con esto\n> Otro.\n\n<details>\n<summary>Más</summary>\n\nOculto.\n\n</details>\n\n"
               "## Preguntas frecuentes\n\nVisita https://ejemplo.com/ayuda. [local](docs/guia.md)\n")
    assert '<h2 id="preguntas-frecuentes">' in page and '<h2 id="índice">' in page
    assert '<section class="footnotes">' in page and "La nota." in page and "[^1]" not in page
    assert '<p class="aviso-titulo">Nota</p>' in page and '<p class="aviso-titulo">Ojo con esto</p>' in page and "[!" not in page
    assert "<details open>" in page  # cerrado, su contenido no se imprime
    assert '<a href="https://ejemplo.com/ayuda">https://ejemplo.com/ayuda</a>.' in page
    assert "docs/guia.md" not in page  # apuntaría a una carpeta del servidor


def test_obsidian_marks_and_emoji():
    page = _md("==marcado== [[Otra nota|alias]] [[Nota suelta]] :rocket: a las 10:30:45 y `==x==`")
    assert "<mark>marcado</mark> alias Nota suelta 🚀 a las 10:30:45 y <code>==x==</code>" in page


def test_formulas_are_drawn_and_prices_are_not():
    page = _md("La energía $E = mc^2$, \\(x_1\\) y\n\n$$\n\\frac{a}{b} = \\begin{pmatrix} 1 & 2 \\\\ 3 & 4 \\end{pmatrix}\n$$\n\n"
               "\\[\n\\sum_{i=1}^{n} i\n\\]\n\nCuesta $5 o $10 y \\(entre paréntesis\\). $\\inventada{x}$ `$a$`")
    assert page.count("<math") == 4 and page.count('<math display="block">') == 2
    assert "<msup><mi>c</mi><mn>2</mn></msup>" in page and "<mfrac>" in page and "<mtable>" in page and "∑" in page
    assert "Cuesta $5 o $10 y (entre paréntesis)." in page
    assert '<code class="tex">$\\inventada{x}$</code>' in page  # lo que no se entiende, tal como está escrito
    assert "<code>$a$</code>" in page


@pytest.mark.parametrize("tex", [
    r"x_1^2 + y_{i,j} \leq \sqrt[3]{27}", r"\int_0^\infty e^{-x^2}\,dx", r"f(x) = \begin{cases} x^2 & \text{si } x > 0 \\ 0 & \text{si no} \end{cases}",
    r"\left\{ x \in \mathbb{Z} : |x| < 5 \right\}", r"\begin{aligned} a &= b \\ &= c \end{aligned}", r"\lim_{x \to 0} \frac{\sin x}{x}", r"\hat{\beta} = (X^\top X)^{-1}",
    r"\overline{AB} \neq \underbrace{a+b}_{\text{suma}}", r"f'(x) = f''(x)", r"\operatorname*{arg\,max}_\theta p(x|\theta) \tag{1}", r"a &= b \\ c &= d", r"\frac12 100\%"])
def test_formula_gives_valid_mathml(tex):
    from tools.office.formulas import mathml

    xml.dom.minidom.parseString(mathml(tex, True))


@pytest.mark.parametrize("tex", [r"\frac{a}{", r"\left( a", r"\begin{matrix} a", "}", "{" * 5000, r"\hat" * 5000, "", "a" * 30_000, r"\begin{matrix} a \end{pmatrix}"])
def test_broken_formula_never_breaks_the_document(tex):
    from tools.office.formulas import Unknown, mathml

    with pytest.raises(Unknown):
        mathml(tex)


def test_markdown_zip_brings_its_images(make_ctx, tmp_path, gotenberg):
    src = tmp_path / "proyecto.zip"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("proyecto/README.md", '# Hola\n\n![Captura](img/captura%201.png)\n\n<img src="img/logo.png" width="80">\n\n![[suelta.png]]\n\n'
                                          "[![Build](https://img.shields.io/x.svg)](https://ejemplo.com)\n\n![no](../../secreto.png)\n")
        for name in ("img/captura 1.png", "img/logo.png", "adjuntos/suelta.png", "img/sin_usar.png"):
            zf.writestr(f"proyecto/{name}", name.encode())
    out = run("markdown-a-pdf", make_ctx("markdown-a-pdf", [src]))
    parts = _parts(gotenberg.calls.last.request)
    page = parts["index.html"].decode()
    names = re.findall(r'<img[^>]* ?src="([^"]+)"', page)
    assert [parts[n] for n in names] == [b"img/captura 1.png", b"img/logo.png", b"adjuntos/suelta.png"]
    assert 'width="80"' in page and not any("sin_usar" in p for p in parts)
    assert '<a href="https://ejemplo.com">Build</a>' in page  # la insignia de internet, por su texto
    assert "2 imagen(es) no se han incluido" in out[0]["note"]
    assert parts["generateDocumentOutline"] == b"true" and out[0]["name"] == "proyecto.pdf"


def test_markdown_alone_says_which_images_are_missing(make_ctx, tmp_path, gotenberg):
    src = tmp_path / "nota.md"
    src.write_text("# Hola\n\n![foto](foto.png)\n", encoding="utf-8")
    out = run("markdown-a-pdf", make_ctx("markdown-a-pdf", [src]))
    assert "1 imagen(es) no se han incluido: sube un ZIP" in out[0]["note"]
    assert b"<img" not in _parts(gotenberg.calls.last.request)["index.html"]


# --- HTML ---------------------------------------------------------------------------------------------------------


def test_saved_page_in_windows_1252_with_accents_in_the_folder(make_ctx, tmp_path, gotenberg):
    """Chrome guarda «La sequía.html» y «La sequía_files/»; con la página en windows-1252 no se cargaba ni el CSS ni la foto."""
    src = tmp_path / "La sequía.zip"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("La sequía.html", ('<html><head><meta charset="windows-1252"><link href="./La sequía_files/estilo.css" rel="stylesheet"></head><body>'
                                       '<p>El año, 15 €</p><img src="./La sequía_files/FOTO.JPG" srcset="https://cdn.ejemplo.com/a.jpg 1x, https://cdn.ejemplo.com/b.jpg 2x">'
                                       '<picture><source srcset="https://cdn.ejemplo.com/c.webp"><img src="./La sequía_files/foto.jpg" '
                                       'srcset="./La%20sequ%C3%ADa_files/foto.jpg 480w, https://cdn.ejemplo.com/d.jpg 800w"></picture></body></html>').encode("cp1252"))
        zf.writestr("La sequía_files/estilo.css", "p{color:red}")
        zf.writestr("La sequía_files/foto.jpg", b"foto")
    out = run("html-a-pdf", make_ctx("html-a-pdf", [src]))
    parts = _parts(gotenberg.calls.last.request)
    page = parts["index.html"].decode("utf-8-sig")
    assert parts["index.html"].startswith(b"\xef\xbb\xbf")  # manda sobre el «windows-1252» que declara la página
    assert "El año, 15 €" in page and "cdn.ejemplo.com" not in page and "<source>" in page
    sources = re.findall(r'(?:src|href|srcset)="([^" ]+)', page)
    assert len(sources) == 4 and all(s in parts for s in sources), sources
    assert "note" not in out[0]


def test_utf8_page_that_claims_latin1_is_not_garbled(make_ctx, tmp_path, gotenberg):
    src = tmp_path / "informe.html"
    src.write_text('<meta charset="iso-8859-1"><p>Año 15 €</p><img src="foto.png">', encoding="utf-8")
    out = run("html-a-pdf", make_ctx("html-a-pdf", [src]))
    data = _parts(gotenberg.calls.last.request)["index.html"]
    assert data.startswith(b"\xef\xbb\xbf") and "Año 15 €" in data.decode("utf-8")
    assert "1 imagen(es) no vienen en el archivo" in out[0]["note"]


@pytest.mark.parametrize("codec,form", [("utf-8", "NFD"), ("cp850", "NFC")])
def test_zip_names_without_the_utf8_flag(tmp_path, codec, form):
    """El Mac comprime en UTF-8 sin decirlo (y con las tildes sueltas) y Windows, antes, en CP850."""
    import unicodedata

    from tools.office.chromium_a_pdf import site_from_zip

    src = tmp_path / "web.zip"
    raw = unicodedata.normalize(form, "Órdenes/año.png").encode(codec)
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("index.html", '<img src="%C3%93rdenes/a%C3%B1o.png">')
        zf.writestr("X" * len(raw), b"foto")
    src.write_bytes(src.read_bytes().replace(b"X" * len(raw), raw))
    files = {name: data for name, data, _ in site_from_zip(src)}
    name = re.search(r'src="([^"]+)"', files["index.html"].decode("utf-8-sig"))[1]
    assert files.get(name) == b"foto"


# --- TXT ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["Artículo ñandú ¿qué? ÁÉÍÓÚ\r\n╔══╗\r\n║ok║\r\n╚══╝\r\n", "Factura nº 5 - Año 1994\nJosé Núñez, Cádiz",
                                  "┌──────┐\n│ ok   │\n└──────┘\n"])
def test_ms_dos_text_is_read_well(text):
    from tools.office.chromium_a_pdf import decode_text

    assert decode_text(text.encode("cp850")) == text


def test_one_broken_byte_does_not_ruin_a_utf8_text():
    from tools.office.chromium_a_pdf import decode_text

    data = ("El año pasado llegó a Cádiz.\n" * 50).encode()
    assert decode_text(data + b"\xc3").count("año pasado llegó a Cádiz") == 50  # registro cortado a media letra


def test_formulas_from_a_chat_reach_word_as_equations(make_ctx, tmp_path):
    from pathlib import Path

    if not Path(get_settings().PANDOC_BIN).is_file():
        pytest.skip("sin pandoc")
    src = tmp_path / "chat.md"
    src.write_text("La raíz \\(x_1\\) y \\(entre paréntesis\\):\n\n\\[\nx^2 = 4\n\\]\n\n`\\(x\\)`\n", encoding="utf-8")
    out = run("markdown-a-docx", make_ctx("markdown-a-docx", [src]))
    with zipfile.ZipFile(io.BytesIO(Path(out[0]["path"]).read_bytes())) as zf:
        document = zf.read("word/document.xml").decode()
    assert document.count("<m:oMath>") == 2 and "(entre paréntesis)" in re.sub("<[^>]*>", "", document) and "\\(x\\)" in document


def test_display_formulas_have_their_space_and_do_not_break_the_paragraph():
    page = _md("antes $$x^2$$ después\n\n$$\ny\n$$\n\n$$z$$\n")
    body = re.sub(r"<math.*?</math>", "F", page[page.index("<body>"):])
    assert '<p>antes <span class="formula">F</span> después</p>' in body and body.count('<div class="formula">F</div>') == 2
