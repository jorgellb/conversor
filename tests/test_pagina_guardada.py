"""D-415: html-a-pdf con páginas guardadas desde el navegador en un solo archivo (MHTML y archivo web de Safari)."""
from __future__ import annotations

import base64
import json
import plistlib
import quopri
import re

import pytest
import respx
from httpx import Response

from core.errors import ToolError
from core.settings import get_settings
from contexto import make_ctx, run  # noqa: F401  (fixture)
from test_chromium_tools import _parts, pdf_bytes  # noqa: F401  (fixture)
from tools.office.chromium_a_pdf import site_from_zip
from tools.office.pagina_guardada import saved_page

URL = "https://www.ejemplo.com/noticias/hoy"
PNG = b"\x89PNG\r\n\x1a\nfoto"
ICON = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><path d="M0 0h8v8z"/></svg>'
CSS = b'@import "cid:css-2@mhtml.blink"; .flecha{mask-image:url("/i/flecha.svg")} body{background:url(fondo.png)}'
HTML = """<!DOCTYPE html><html><head><meta charset="windows-1252"><title>Año</title>
<link rel="stylesheet" href="https://www.ejemplo.com/css/a.css"></head><body style="background:url(&quot;https://www.ejemplo.com/i/fondo.png&quot;)">
<h1>Peña y Łukasz</h1><a id="otra" href="/deportes?a=1&amp;b=2">Deportes</a> <a id="nota" href="https://www.ejemplo.com/noticias/hoy#nota">1</a>
<a id="foto" href="https://www.ejemplo.com/i/grande.jpg">Ampliar</a>
<img id="una" src="https://www.ejemplo.com/i/uno.png?w=1&amp;h=2" srcset="https://www.ejemplo.com/i/dos.png 2x">
<picture><source media="(min-width: 980px)" srcset="https://www.ejemplo.com/i/ancha.webp?w=900"><img alt="Ancha" src="https://www.ejemplo.com/i/no-vino.jpg" loading="lazy"></picture>
<iframe src="cid:frame-2@mhtml.blink"></iframe><img src="https://cuenta.ejemplo.net/visita" width="1" height="1"></body></html>"""


def _mhtml(parts, crlf="\r\n") -> bytes:
    out = ["From: <Saved by Blink>", f"Snapshot-Content-Location: {URL}", "Subject: =?utf-8?Q?A=C3=B1o?=", "MIME-Version: 1.0",
           'Content-Type: multipart/related;', '\ttype="text/html";', '\tboundary="----Limite--x----"', "", ""]
    for kind, location, cid, data in parts:
        text = kind.startswith("text/")
        out += ["------Limite--x----", f"Content-Type: {kind}", *([f"Content-ID: <{cid}>"] if cid else []),
                f"Content-Transfer-Encoding: {'quoted-printable' if text else 'base64'}", *([f"Content-Location: {location}"] if location else []), "",
                (quopri.encodestring(data) if text else base64.encodebytes(data)).decode("ascii")]
    return crlf.join([*out, "------Limite--x------", ""]).encode("ascii")


PARTS = [
    ("text/html", URL, "frame-1@mhtml.blink", HTML.encode("utf-8")),
    ("text/css", "https://www.ejemplo.com/css/a.css", "", CSS),
    ("text/css", "", "css-2@mhtml.blink", b"h1{color:red}"),
    ("image/svg+xml", "https://www.ejemplo.com/i/flecha.svg", "", ICON),
    ("image/png", "https://www.ejemplo.com/i/fondo.png", "", PNG),
    ("image/png", "https://www.ejemplo.com/i/uno.png?w=1&h=2", "", PNG),
    ("image/webp", "https://www.ejemplo.com/i/ancha.webp?w=900", "", b"RIFF0000WEBP"),
    ("text/html", "https://www.ejemplo.com/marco", "frame-2@mhtml.blink", b"<p>Marco</p>"),
    ("image/jpeg", "https://www.ejemplo.com/i/grande.jpg", "", b"\xff\xd8\xffgrande"),
]


@pytest.fixture
def mhtml(tmp_path):
    path = tmp_path / "noticia.mhtml"
    path.write_bytes(_mhtml(PARTS))
    return path


def _tag(page: str, key: str) -> str:
    return next(t for t in re.findall(r"<[a-z][^>]*>", page) if key in t)


def test_mhtml_page_finds_everything_it_brought(mhtml):
    files = saved_page(mhtml, "mhtml")
    by_name = {name: (data, mime) for name, data, mime in files}
    assert files[0][0] == "index.html" and len(by_name) == len(PARTS)
    page = files[0][1].decode("utf-8-sig")
    assert "Peña y Łukasz" in page  # aunque diga windows-1252
    css = re.search(r'<link rel="stylesheet" href="([^"]+)"', page)[1]
    assert css.endswith(".css") and by_name[css][1] == "text/css"
    una = _tag(page, 'id="una"')
    assert by_name[re.search(r'src="([^"]+)"', una)[1]][0] == PNG and "srcset" not in una
    assert by_name[re.search(r"background:url\(([^)]+)\)", page)[1]][0] == PNG
    frame = re.search(r'<iframe src="([^"]+)"', page)[1]
    assert frame.endswith(".html") and b"Marco" in by_name[frame][0]


def test_mhtml_links_work_in_the_pdf(mhtml):
    page = saved_page(mhtml, "mhtml")[0][1].decode("utf-8-sig")
    assert 'href="https://www.ejemplo.com/deportes?a=1&amp;b=2"' in _tag(page, 'id="otra"')
    assert 'href="#nota"' in _tag(page, 'id="nota"')
    assert 'href="https://www.ejemplo.com/i/grande.jpg"' in _tag(page, 'id="foto"')


def test_picture_keeps_the_photo_that_was_on_screen(mhtml):
    """The Guardian: la foto guardada es la de la pantalla ancha, y en el papel Chromium pedía otra que no ha venido."""
    files = saved_page(mhtml, "mhtml")
    page = files[0][1].decode("utf-8-sig")
    assert "<picture" not in page and "no-vino" not in page
    tag = _tag(page, 'alt="Ancha"')
    assert dict((n, d) for n, d, _ in files)[re.search(r'src="([^"]+)"', tag)[1]].startswith(b"RIFF")


def test_styles_carry_their_icons_and_imports(mhtml):
    """developer.mozilla.org: los iconos con `mask-image` salían como cuadrados azules."""
    files = {n: d for n, d, _ in saved_page(mhtml, "mhtml")}
    css = next(d.decode("utf-8-sig") for n, d in files.items() if n.endswith(".css") and b"mask-image" in d)
    assert base64.b64decode(re.search(r'mask-image:url\(data:image/svg\+xml;base64,([^)]+)\)', css)[1]) == ICON
    assert files[re.search(r'@import "([^"]+)"', css)[1]].endswith(b"h1{color:red}")
    assert "url(fondo.png)" in css  # relativa a /css/: esa no ha venido


def test_icons_of_a_zip_also_go_inside_its_styles(tmp_path):
    import zipfile

    path = tmp_path / "web.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("index.html", '<link rel="stylesheet" href="css/a.css"><img src="i/x.svg">')
        zf.writestr("css/a.css", "i{mask:url(../i/x.svg)} b{mask:url('../i/grande.svg')}")
        zf.writestr("i/x.svg", ICON)
        zf.writestr("i/grande.svg", ICON + b" " * 40_000)
    files = {n: d for n, d, _ in site_from_zip(path)}
    css = files["css__a.css"].decode("utf-8-sig")
    assert css.startswith("i{mask:url(data:image/svg+xml;base64,") and "url('i__grande.svg')" in css
    assert b'<img src="i__x.svg">' in files["index.html"]


@pytest.mark.parametrize("fmt", [plistlib.FMT_BINARY, plistlib.FMT_XML])
def test_safari_web_archive(tmp_path, fmt):
    path = tmp_path / "noticia.webarchive"
    main = {"WebResourceData": HTML.encode("latin-1", "xmlcharrefreplace"), "WebResourceURL": URL, "WebResourceMIMEType": "text/html",
            "WebResourceTextEncodingName": "ISO-8859-1", "WebResourceFrameName": ""}
    path.write_bytes(plistlib.dumps({
        "WebMainResource": main,
        # Safari no siempre dice de qué tipo es cada recurso.
        "WebSubresources": [{"WebResourceData": PNG, "WebResourceURL": "https://www.ejemplo.com/i/uno.png?w=1&h=2"},
                            {"WebResourceData": CSS, "WebResourceURL": "https://www.ejemplo.com/css/a.css", "WebResourceMIMEType": "text/css"}],
        "WebSubframeArchives": [{"WebMainResource": {"WebResourceData": b"<p>Marco</p>", "WebResourceURL": "https://www.ejemplo.com/marco",
                                                     "WebResourceMIMEType": "text/html"}}],
    }, fmt=fmt))
    files = saved_page(path, "webarchive")
    page = files[0][1].decode("utf-8-sig")
    assert "Peña" in page and [n.rsplit(".", 1)[1] for n, _, _ in files] == ["html", "png", "css", "html"]
    assert f'src="{files[1][0]}"' in _tag(page, 'id="una"')


@pytest.mark.parametrize(("ext", "data", "code"), [
    ("webarchive", b"bplist00\x00\x01basura", "CORRUPT_FILE"),
    ("webarchive", plistlib.dumps({"WebMainResource": "no"}), "CORRUPT_FILE"),
    ("webarchive", plistlib.dumps(["no"]), "CORRUPT_FILE"),
    ("mhtml", b"MIME-Version: 1.0\r\n\r\nhola", "CORRUPT_FILE"),
    ("mhtml", _mhtml([("image/png", "https://a.b/c.png", "", PNG)]), "CORRUPT_FILE"),
])
def test_damaged_saved_page(tmp_path, ext, data, code):
    path = tmp_path / f"rota.{ext}"
    path.write_bytes(data)
    with pytest.raises(ToolError) as err:
        saved_page(path, ext)
    assert err.value.code == code


def _options(parts) -> dict:
    return json.loads(re.search(r"return prepararPagina\((\{.*\})\);\n\}\)\(\)$", parts["waitForExpression"].decode())[1])


@respx.mock
def test_saved_pages_are_cleaned_and_own_documents_are_not(make_ctx, mhtml, tmp_path, pdf_bytes):
    """En un documento propio, una cabecera fija es un membrete que se repite adrede en cada hoja."""
    route = respx.post(f"{get_settings().GOTENBERG_URL.rstrip('/')}/forms/chromium/convert/html").mock(return_value=Response(200, content=pdf_bytes))
    own, chrome = tmp_path / "informe.html", tmp_path / "guardada.html"
    own.write_text("<header style='position:fixed'>Membrete</header><p>Hola</p>", encoding="utf-8")
    chrome.write_text("<!DOCTYPE html>\n<!-- saved from url=(0036)https://www.ejemplo.com/noticias/hoy -->\n<html><p>Hola</p></html>", encoding="utf-8")
    out = run("html-a-pdf", make_ctx("html-a-pdf", [own, chrome, mhtml]))
    clean = {"limpiar": True, "recorrer": True, "hojas": True}
    assert [_options(_parts(c.request)) for c in route.calls] == [{"limpiar": False, "recorrer": True, "hojas": False}, clean, clean]
    assert [o["name"] for o in out][:3] == ["informe.pdf", "guardada.pdf", "noticia.pdf"]
    assert all("note" not in o for o in out[:3])  # el punto de contar visitas no es una foto que falte
    run("html-a-pdf", make_ctx("html-a-pdf", [mhtml], {"limpiar": False}))
    assert _options(_parts(route.calls.last.request))["limpiar"] is False


@respx.mock
def test_photos_not_saved_with_the_page_are_announced(make_ctx, tmp_path, pdf_bytes):
    respx.post(f"{get_settings().GOTENBERG_URL.rstrip('/')}/forms/chromium/convert/html").mock(return_value=Response(200, content=pdf_bytes))
    path = tmp_path / "larga.mht"
    path.write_bytes(_mhtml([("text/html", URL, "", b'<img src="/i/abajo.jpg" loading="lazy"><p>Hola</p>')]))
    out = run("html-a-pdf", make_ctx("html-a-pdf", [path]))
    assert out[0]["name"] == "larga.pdf" and out[0]["note"].startswith("1 imagen(es) no se guardaron con la página")
