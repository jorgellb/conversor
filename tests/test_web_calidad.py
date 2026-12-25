"""D-414: web-a-pdf y captura-web con páginas de verdad: cómo se presenta Chromium, qué se hace en la página y cuánto pesa."""
from __future__ import annotations

import io
import json
import re

import numpy as np
import pikepdf
import pytest
import respx
from httpx import Response
from PIL import Image

from core.errors import DETAILS, ToolError
from core.settings import get_settings
from contexto import make_ctx, run  # noqa: F401  (fixture)
from test_chromium_tools import _parts, pdf_bytes  # noqa: F401  (fixture)
from tools.office import web_a_pdf

HTML = {"content-type": "text/html; charset=utf-8"}


def _route(path: str) -> str:
    return f"{get_settings().GOTENBERG_WEB_URL.rstrip('/')}/forms/chromium/{path}"


def _pdf(*images: pikepdf.Dictionary | tuple[bytes, dict]) -> bytes:
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(595, 842))
    page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary())
    for i, (data, extra) in enumerate(images):
        page.Resources.XObject[f"/X{i}"] = pdf.make_stream(data, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, BitsPerComponent=8, **extra)
    page.Contents = pdf.make_stream(b" ".join(b"q 200 0 0 200 20 %d cm /X%d Do Q" % (20 + 210 * i, i) for i in range(len(images))))
    out = io.BytesIO()
    pdf.save(out, compress_streams=True, stream_decode_level=pikepdf.StreamDecodeLevel.none, recompress_flate=True)
    return out.getvalue()


def _rgb(array: np.ndarray) -> tuple[bytes, dict]:
    return array.tobytes(), {"Width": array.shape[1], "Height": array.shape[0], "ColorSpace": pikepdf.Name.DeviceRGB}


def _photo(width: int, height: int) -> np.ndarray:
    """Con el grano de una foto: sin pérdida apenas se comprime."""
    rng = np.random.default_rng(1)
    x, out = np.arange(width), np.empty((height, width, 3), np.uint8)
    for y in range(height):  # fila a fila: de una vez pasaba de la memoria que tiene la imagen de la firma (D-427)
        base = np.stack([128 + 90 * np.sin(x / 90), np.full(width, 128 + 90 * np.cos(y / 70)), 128 + 60 * np.sin((x + y) / 110)], axis=-1)
        out[y] = np.clip(base + rng.normal(0, 6, base.shape), 0, 255)
    return out


def _images(path) -> list[tuple[str, int, int]]:
    with pikepdf.open(path) as pdf:
        return [(str(v.Filter), int(v.Width), int(v.Height)) for _, v in sorted(pdf.pages[0].Resources.XObject.items())]


@respx.mock
def test_chromium_presents_itself_like_the_first_visit(make_ctx, pdf_bytes):
    page = respx.get("https://www.ejemplo.com/").mock(return_value=Response(200, headers=HTML, content=b"<html>hola</html>"))
    route = respx.post(_route("convert/url")).mock(return_value=Response(200, content=pdf_bytes))
    ctx = make_ctx("web-a-pdf", [], {"url": "https://www.ejemplo.com/"})
    ctx.locale = "en"
    run("web-a-pdf", ctx)
    parts, first = _parts(route.calls.last.request), page.calls.last.request
    assert parts["userAgent"].decode() == first.headers["user-agent"]
    assert "Headless" not in first.headers["user-agent"] and first.headers["user-agent"].endswith("ConversorPDF")
    assert json.loads(parts["extraHttpHeaders"]) == {"Accept-Language": first.headers["accept-language"]}
    assert first.headers["accept-language"].startswith("en")


@respx.mock
@pytest.mark.parametrize(("tool", "path", "options", "wanted"), [
    ("web-a-pdf", "convert/url", {}, {"limpiar": True, "recorrer": True, "hojas": True}),
    ("web-a-pdf", "convert/url", {"limpiar": False}, {"limpiar": False, "recorrer": True, "hojas": True}),
    ("captura-web", "screenshot/url", {}, {"limpiar": True, "recorrer": True, "hojas": False}),
    ("captura-web", "screenshot/url", {"pagina_completa": False}, {"limpiar": True, "recorrer": False, "hojas": False}),
])
def test_page_is_prepared_before_printing(make_ctx, pdf_bytes, tool, path, options, wanted):
    respx.get("https://www.ejemplo.com/").mock(return_value=Response(200, headers=HTML, content=b"<html>hola</html>"))
    content = pdf_bytes if tool == "web-a-pdf" else b"\x89PNG\r\n\x1a\nfalso"
    route = respx.post(_route(path)).mock(return_value=Response(200, content=content))
    run(tool, make_ctx(tool, [], {"url": "https://www.ejemplo.com/", **options}))
    expression = _parts(route.calls.last.request)["waitForExpression"].decode()
    assert web_a_pdf.PREPARE.read_text(encoding="utf-8") in expression
    assert json.loads(re.search(r"return prepararPagina\((\{.*\})\);\n\}\)\(\)$", expression)[1]) == wanted


@respx.mock
@pytest.mark.parametrize("status", [401, 403, 429])
@pytest.mark.parametrize(("tool", "path"), [("web-a-pdf", "convert/url"), ("captura-web", "screenshot/url")])
def test_site_that_refuses_programs_says_what_to_do(make_ctx, tool, path, status):
    # La primera visita no decide: hay webs que rechazan a un programa y dejan pasar a Chromium.
    respx.get("https://www.ejemplo.com/").mock(return_value=Response(status, headers=HTML, content=b"<p>no</p>"))
    route = respx.post(_route(path)).mock(return_value=Response(409, text=f"Invalid HTTP status code from the main page: {status}: "))
    with pytest.raises(ToolError) as err:
        run(tool, make_ctx(tool, [], {"url": "https://www.ejemplo.com/"}))
    assert route.called and (err.value.code, err.value.detail) == ("URL_UNREACHABLE", "web_blocked")
    assert "HTML a PDF" in DETAILS["web_blocked"]["es"]


@respx.mock
def test_missing_page_is_not_a_refusal(make_ctx):
    respx.get("https://www.ejemplo.com/").mock(return_value=Response(404, headers=HTML, content=b"<p>no</p>"))
    with pytest.raises(ToolError) as err:
        run("web-a-pdf", make_ctx("web-a-pdf", [], {"url": "https://www.ejemplo.com/"}))
    assert err.value.code == "URL_UNREACHABLE" and err.value.detail != "web_blocked"


@respx.mock
def test_photos_stop_weighing_like_a_bitmap(make_ctx):
    """Las fotos WebP y AVIF llegan sin pérdida: nasa.gov daba 95 MB y elpais.com 84."""
    photo = _photo(3600, 1500)
    flat = np.full((400, 900, 3), 255, np.uint8)  # un logotipo: colores lisos y bordes limpios
    flat[100:300, 200:700] = (200, 30, 40)
    small = _photo(40, 40)
    heavy = _pdf(_rgb(photo), _rgb(flat), _rgb(small))
    respx.get("https://www.ejemplo.com/").mock(return_value=Response(200, headers=HTML, content=b"<html>hola</html>"))
    respx.post(_route("convert/url")).mock(return_value=Response(200, content=heavy))
    out = run("web-a-pdf", make_ctx("web-a-pdf", [], {"url": "https://www.ejemplo.com/"}))
    images = _images(out[0]["path"])
    # A los puntos por pulgada de como se ve en la hoja (D-421), no de la hoja entera.
    assert images[0][0] == "/DCTDecode" and images[0][2] == round(200 / 72 * web_a_pdf.PHOTO_DPI)
    assert images[1:] == [("/FlateDecode", 900, 400), ("/FlateDecode", 40, 40)]
    with open(out[0]["path"], "rb") as f:
        assert len(f.read()) < len(heavy) / 8
    with pikepdf.open(out[0]["path"]) as pdf:
        again = pikepdf.PdfImage(pdf.pages[0].Resources.XObject["/X0"]).as_pil_image().convert("RGB")
    wanted = Image.fromarray(photo).resize(again.size, Image.LANCZOS)
    assert np.abs(np.asarray(again, int) - np.asarray(wanted, int)).mean() < 4


def test_light_page_is_left_as_it_came(tmp_path, pdf_bytes):
    path = tmp_path / "pagina.pdf"
    path.write_bytes(pdf_bytes)
    web_a_pdf.lighter_photos(path, "A4")
    assert path.read_bytes() == pdf_bytes and [p.name for p in tmp_path.iterdir()] == ["pagina.pdf"]
