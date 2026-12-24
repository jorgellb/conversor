"""F6-K (7.13, D-227): latex-a-pdf con Tectonic y Landlock (16.4: `\\input{/etc/hostname}`) y draw.io con su visor."""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.parse
import zipfile
import zlib
from pathlib import Path

import pytest
import respx
from httpx import Response

from core.errors import ToolError
from core.settings import get_settings
from test_media_tools import _gotenberg
from contexto import make_ctx, run  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[1]
HOST = socket.gethostname()
needs_tectonic = pytest.mark.skipif(not Path(get_settings().TECTONIC_BIN).is_file(), reason="sin Tectonic (infra/tectonic/fetch.sh)")


def _write(tmp_path: Path, name: str, data: str | bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def _pdf_text(path: str) -> str:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(path)
    return "".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))


# --- LaTeX ------------------------------------------------------------------------------------------------------------


@needs_tectonic
def test_latex_compiles_with_math_and_accents(make_ctx, tmp_path):
    tex = "\\documentclass{article}\\usepackage{amsmath}\\begin{document}Año y canción: $\\sum_{i=1}^{n} i$.\\end{document}\n"
    out = run("latex-a-pdf", make_ctx("latex-a-pdf", [_write(tmp_path, "apuntes.tex", tex)]))
    assert out[0]["name"] == "apuntes.pdf" and "Año y canción" in _pdf_text(out[0]["path"])


@needs_tectonic
def test_latex_cache_never_expires():
    """Tectonic vuelve a mirar en la red el paquete 7 días después de la fecha de `hashes/*.lock`, y sin red ni certificados
    (Landlock) se cae: la precarga la deja en el futuro para que la imagen no caduque (D-358)."""
    locks = list((Path(get_settings().TECTONIC_CACHE) / "bundles/hashes").glob("*.lock"))
    assert locks
    for lock in locks:
        assert int(lock.read_text()) > time.time() + 10 * 365 * 86400, f"{lock.name} caduca: ¿se ha llenado con infra/tectonic/precarga.sh?"


@needs_tectonic
def test_latex_cannot_read_server_files(make_ctx, tmp_path):
    """16.4: el .tex no puede leer /etc/hostname (Landlock): no compila y el registro no contiene el archivo."""
    from tools.sandbox import abi

    if abi() < 1:
        pytest.skip("núcleo sin Landlock")
    tex = "\\documentclass{article}\\begin{document}X\\input{/etc/hostname}\\end{document}\n"
    out = run("latex-a-pdf", make_ctx("latex-a-pdf", [_write(tmp_path, "malo.tex", tex)]))
    assert out[0]["name"] == "malo-registro.log" and "No se ha podido compilar" in out[0]["note"]
    assert HOST not in Path(out[0]["path"]).read_text() and HOST not in out[0]["note"]


@needs_tectonic
def test_latex_zip_project_with_image(make_ctx, tmp_path):
    from PIL import Image

    img = tmp_path / "logo.png"
    Image.new("RGB", (40, 20), "red").save(img)
    packed = tmp_path / "tesis.zip"
    with zipfile.ZipFile(packed, "w") as zf:
        zf.writestr("tesis/capitulos/uno.tex", "Capítulo uno.")
        zf.writestr("tesis/main.tex", "\\documentclass{article}\\usepackage{graphicx}\\begin{document}"
                                      "\\input{capitulos/uno}\\includegraphics{img/logo.png}\\end{document}")
        zf.write(img, "tesis/img/logo.png")
    out = run("latex-a-pdf", make_ctx("latex-a-pdf", [packed]))
    assert out[0]["name"] == "tesis.pdf" and "Capítulo uno" in _pdf_text(out[0]["path"]) and "tesis/main.tex" in out[0]["note"]


def test_latex_zip_without_main(make_ctx, tmp_path):
    packed = tmp_path / "x.zip"
    with zipfile.ZipFile(packed, "w") as zf:
        zf.writestr("a.tex", "sin clase")
    if not Path(get_settings().TECTONIC_BIN).is_file():
        pytest.skip("sin Tectonic")
    with pytest.raises(ToolError) as err:
        run("latex-a-pdf", make_ctx("latex-a-pdf", [packed]))
    assert err.value.detail == "latex_no_main"


def test_first_error_hides_server_paths():
    from tools.utils.latex import first_error

    log = "blah\n! LaTeX Error: File `/opt/tectonic/cache/x/foo.sty' not found.\nl.3 \\usepackage{foo}\n"
    assert first_error(log) == "«LaTeX Error: File `foo.sty' not found.» (línea 3)"


# --- draw.io ----------------------------------------------------------------------------------------------------------

DIAGRAM = ('<mxfile><diagram id="a" name="Flujo"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
           '<mxCell id="2" value="Inicio ñ" style="rounded=1;" vertex="1" parent="1"><mxGeometry x="40" y="40" width="120" height="60" as="geometry"/></mxCell>'
           '<mxCell id="3" value="Fin" style="ellipse;" vertex="1" parent="1"><mxGeometry x="400" y="40" width="80" height="80" as="geometry"/></mxCell>'
           '</root></mxGraphModel></diagram></mxfile>')


def _compressed(xml: str, name: str) -> str:
    raw = urllib.parse.quote(xml, safe="").encode()
    deflater = zlib.compressobj(9, zlib.DEFLATED, -15)
    data = base64.b64encode(deflater.compress(raw) + deflater.flush()).decode()
    return f'<diagram id="b" name="{name}">{data}</diagram>'


def test_pages_plain_and_compressed():
    from tools.office.drawio import pages

    model = DIAGRAM.split("<diagram", 1)[1].split(">", 1)[1].rsplit("</diagram>", 1)[0]
    raw = DIAGRAM.replace("</mxfile>", _compressed(model.replace("Fin", "Final"), "Segunda") + '<diagram name="Vacía"/></mxfile>')
    info = pages(raw.encode())
    assert [name for name, _ in info] == ["Flujo", "Segunda", "Vacía"]
    assert 'value="Fin"' in info[0][1] and 'value="Final"' in info[1][1] and "<mxGraphModel>" in info[2][1]
    assert pages(info[0][1].encode())[0][1] == info[0][1]  # el .xml de una sola página, sin <mxfile>
    with pytest.raises(ToolError):
        pages(b'<?xml version="1.0"?><!DOCTYPE m [<!ENTITY x SYSTEM "file:///etc/passwd">]><mxfile>&x;</mxfile>')
    with pytest.raises(ToolError) as err:
        pages(b"<Factura/>")  # un .xml cualquiera
    assert err.value.detail == "drawio_empty"


def test_drawio_icons_go_inside_and_the_rest_is_reported(tmp_path):
    from tools.office.drawio import scan

    (tmp_path / "dentro" / "img/lib/azure2").mkdir(parents=True)
    (tmp_path / "dentro" / "img/lib/azure2/Máquina 1.svg").write_text("<svg/>")
    (tmp_path / "secreto.svg").write_text("<svg>no</svg>")

    def cell(style, value=""):
        return f'<mxCell id="x" value="{value}" style="{style}" vertex="1" parent="1"/>'

    html = "&lt;img src=&quot;https://app.diagrams.net/img/lib/azure2/Máquina%201.svg&quot;&gt;&lt;img src='https://otra.es/a.png'&gt;"
    raw = ('<mxGraphModel><root><mxCell id="0"/>' + cell("shape=image;image=img/lib/azure2/Máquina%201.svg;aspect=fixed;") + cell("html=1;", html)
           + cell("image;image=img/lib/../../../secreto.svg;") + cell("image=data:image/png,AAAA;") + cell("image=https://otra.es/a.png;")
           + cell("fontSource=https%3A%2F%2Ffonts.googleapis.com;") + "</root></mxGraphModel>")
    ((_, xml),), missing = scan(raw.encode(), tmp_path / "dentro")
    assert "image=data:image/svg+xml,PHN2Zy8+;aspect=fixed;" in xml  # sin «;base64»: en un estilo, el «;» separa claves
    assert "data:image/svg+xml;base64,PHN2Zy8+" in xml and "image=data:image/png,AAAA;" in xml
    assert missing.external == {"img/lib/../../../secreto.svg", "https://otra.es/a.png"} and missing.fonts


@respx.mock
def test_drawio_pdf_and_png_requests(make_ctx, tmp_path, fixtures_dir, monkeypatch):
    for name in ("viewer.js", "stencils.min.js", "drawio-mathjax.min.js"):
        (tmp_path / name).write_text(f"/* {name} */")
    monkeypatch.setattr(get_settings(), "DRAWIO_VIEWER", tmp_path / "viewer.js")
    pdf_bytes = (fixtures_dir / "texto.pdf").read_bytes()
    chromium = respx.post(_gotenberg("/forms/chromium/convert/html")).mock(return_value=Response(200, content=pdf_bytes))
    shot = respx.post(_gotenberg("/forms/chromium/screenshot/html")).mock(return_value=Response(200, content=b"\x89PNG fake"))
    src = _write(tmp_path, "flujo.drawio", DIAGRAM)
    out = run("drawio-a-pdf", make_ctx("drawio-a-pdf", [src]))
    body = chromium.calls.last.request.content
    assert out[0]["name"] == "flujo.pdf" and b'name="preferCssPageSize"\r\n\r\ntrue' in body and b"window.ready === true" in body
    assert b'filename="viewer.js"' in body and b"stencils.min.js" not in body and b'filename="drawio-mathjax' not in body
    # Dos páginas con el mismo nombre, una con una forma de AWS y la otra con fórmulas: cada imagen recibe solo lo suyo.
    aws = DIAGRAM.replace("ellipse;", "shape=mxgraph.aws4.resourceIcon;").removesuffix("</mxfile>")
    maths = DIAGRAM.replace("<mxGraphModel>", '<mxGraphModel math="1">').replace("Inicio", "Fórmula").removeprefix("<mxfile>")
    out = run("drawio-a-png", make_ctx("drawio-a-png", [_write(tmp_path, "dos.xml", aws + maths)], {"escala": 3, "transparente": True}))
    first, second = (c.request.content for c in shot.calls)
    assert [o["name"] for o in out][:2] == ["dos-Flujo.png", "dos-Flujo-2.png"]
    assert b'name="clip"\r\n\r\nfalse' in first and b'name="omitBackground"\r\n\r\ntrue' in first and b'"scale": 3' in first
    assert b'filename="stencils.min.js"' in first and b'filename="drawio-mathjax.min.js"' not in first and "Fórmula".encode() not in first
    assert b'filename="stencils.min.js"' not in second and b'filename="drawio-mathjax.min.js"' in second


def test_drawio_renders_offline_in_chromium(tmp_path):
    """El HTML de la herramienta con el visor real, en Chromium sin red (Playwright de las e2e).

    Los textos con formato (`html=1`, casi todos) hacían que el dibujo ocupara 4 × 7 píxeles de la imagen (D-404)."""
    viewer = Path(get_settings().DRAWIO_VIEWER)
    if not viewer.is_file():
        viewer = Path.home() / ".cache/conversor-motores/drawio/viewer-static.min.js"
    if not viewer.is_file() or not shutil.which("node") or not (ROOT / "node_modules" / "playwright").exists():
        pytest.skip("sin visor de draw.io o sin Playwright")
    from tools.office.drawio import MATHJAX, STENCILS, page_html, pages

    flow = pages(DIAGRAM.replace("rounded=1;", "rounded=1;html=1;whiteSpace=wrap;").replace("ellipse;", "ellipse;html=1;").encode())[0][1]
    tall = flow.replace('x="400" y="40"', 'x="40" y="900"')
    rich = flow.replace("<mxGraphModel>", '<mxGraphModel math="1">').replace("Inicio ñ", r"\(x^2\)").replace(
        "ellipse;", "shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.s3;")
    (tmp_path / "hojas.html").write_bytes(page_html([flow, tall], paper=(210, 297)))
    (tmp_path / "suelto.html").write_bytes(page_html([rich], scale=2, transparent=True))
    # D-230: si el visor no puede con la página, `window.ready` llega igual y el error sale como excepción (409 en Gotenberg).
    (tmp_path / "roto.html").write_bytes(page_html(["<mxfile><diagram>%%%</diagram></mxfile>"]).replace(b"new GraphViewer(", b"nada("))
    shutil.copyfile(viewer, tmp_path / "viewer.js")
    for name in (STENCILS, MATHJAX):
        shutil.copyfile(viewer.with_name(name), tmp_path / name)
    script = tmp_path / "render.cjs"
    script.write_text(
        "const { chromium } = require('playwright');(async () => {"
        "const b = await chromium.launch(process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {});"
        "const out = {}, ext = [], errs = [];"
        "for (const name of ['hojas', 'suelto', 'roto']) { const p = await b.newPage();"
        "p.on('request', r => { if (!/^(file|data|blob):/.test(r.url())) ext.push(r.url()); });"
        "p.on('pageerror', e => errs.push(name + ' ' + e.message)); await p.route(/^https?:/, r => r.abort());"
        "await p.goto('file://' + process.argv[2] + '/' + name + '.html');"
        "await p.waitForFunction('window.ready === true', null, { timeout: 40000 }); await p.waitForTimeout(200);"
        "out[name] = await p.evaluate(() => ({ text: document.body.innerText, css: [...document.querySelectorAll('style')].pop().textContent,"
        "math: document.querySelectorAll('mjx-container').length, icon: Math.max(0, ...[...document.querySelectorAll('section path')].filter(x => !x.closest('mjx-container')).map(x => x.getAttribute('d').length)),"
        "boxes: [...document.querySelectorAll('section > svg, section div > svg, section svg')].filter(s => s.closest('section') && s.hasAttribute('viewBox')"
        " && !s.closest('mjx-container')).map(s => { const r = s.getBoundingClientRect(); return [s.getAttribute('viewBox'), Math.round(r.width), Math.round(r.height)]; }) }));"
        "await p.close(); } console.log(JSON.stringify({ out, ext, errs })); await b.close(); })();")
    env = {**os.environ, "NODE_PATH": str(ROOT / "node_modules")}
    result = subprocess.run(["node", str(script), str(tmp_path)], capture_output=True, text=True, timeout=170, env=env)
    assert result.returncode == 0 and result.stdout.strip(), result.stderr[-2000:]
    data = json.loads(result.stdout.strip().splitlines()[-1])
    assert data["ext"] == []  # nada se pide a la web de draw.io
    assert len(data["errs"]) == 1 and data["errs"][0].startswith("roto drawio:")
    sheets, alone = data["out"]["hojas"], data["out"]["suelto"]
    assert "Inicio ñ" in sheets["text"] and "Fin" in sheets["text"]
    (view, width, _), (tall_view, _, tall_height) = sheets["boxes"]
    w, h = (float(v) for v in view.split()[2:])
    assert 455 <= w <= 470 and 95 <= h <= 110 and 900 < float(tall_view.split()[3]) < 1000  # el dibujo y sus 10 px de borde
    assert 900 < width <= 2 * w and 850 < tall_height < 1050  # cada página llena su hoja (como mucho, al doble)
    assert "@page p0{size:297mm 210mm" in sheets["css"] and "@page p1{size:210mm 297mm" in sheets["css"]
    assert alone["math"] == 1 and alone["icon"] > 200  # la fórmula y el cubo de S3, no un cuadrado liso
    assert alone["boxes"][0][1] == pytest.approx(2 * float(alone["boxes"][0][0].split()[2]), abs=2)
