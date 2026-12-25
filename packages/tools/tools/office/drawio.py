"""drawio-a-pdf y drawio-a-png (7.13, F6-K, D-227 y D-404): el visor oficial de draw.io en el Chromium de Gotenberg.

En lugar de draw.io de escritorio (Electron con Xvfb, más de 400 MB en la imagen), el diagrama se dibuja con el mismo
motor que usa draw.io (`viewer-static.min.js` de jgraph/drawio, Apache-2.0, fijado por versión y SHA-256 en
infra/drawio/fetch.sh) dentro del Chromium de `gotenberg`, que no tiene red. El XML se lee antes con defusedxml: se cuentan
las páginas, se descomprimen y los iconos de la biblioteca de draw.io (Azure, IBM, SAP…), que el visor pediría a su web, se
ponen dentro; las formas de AWS, Cisco o Citrix van en `stencils.min.js`. Las fórmulas las escribe su MathJax. Lo que ocupa cada página lo mide el visor, que es quien sabe lo que
ocupan los textos: con `getBBox()` un texto con formato mide 20.000 px y el dibujo salía diminuto (D-404).
"""
from __future__ import annotations

import base64
import html
import io
import json
import re
import urllib.parse
import zlib
from pathlib import Path

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name
from tools.office import gotenberg
from tools.pdf.common import with_batch_zip

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 100
MAX_PNG_SIDE = 8000
MAX_INFLATED = 50 * 1024 * 1024  # entre todas las páginas comprimidas (D-230)
MAX_ICONS = 30 * 1024 * 1024  # iconos puestos dentro, ya en Base64
MAX_CELLS = 100_000
BORDER = 10
MARGIN_MM = 10
MM_PX = 96 / 25.4
MAX_ZOOM = 2  # un diagrama de dos cajas no se amplía hasta llenar la hoja

STENCILS = "stencils.min.js"
MATHJAX = "drawio-mathjax.min.js"  # con ese nombre lo pide el visor
WAIT = {"waitForExpression": "window.ready === true", "failOnConsoleExceptions": "true"}
NOTES = {
    "es": {"pages": "{n} página(s) del diagrama.", "external": "{n} imagen(es) que el diagrama carga de internet no se incluyen.",
           "fonts": "Las letras que carga de internet se cambian por una parecida."},
    "en": {"pages": "{n} diagram page(s).", "external": "{n} image(s) the diagram loads from the internet are not included.",
           "fonts": "The fonts it loads from the internet are replaced with a similar one."},
}
# Iconos de draw.io: rutas relativas a su web o con ella delante.
ICON_RE = re.compile(r"(?:https?://(?:[\w-]+\.)?(?:diagrams\.net|draw\.io)/|/)?(img/[\w./%() &+,-]+\.(?:svg|png|gif|jpe?g))", re.I)
STYLE_IMAGE_RE = re.compile(r"(?<![\w])image=([^;]*)")
HTML_IMAGE_RE = re.compile(r"(<img\b[^>]*?\bsrc\s*=\s*)([\"'])(.*?)\2", re.I | re.S)
ICON_MIME = {"svg": "image/svg+xml", "png": "image/png", "gif": "image/gif", "jpg": "image/jpeg", "jpeg": "image/jpeg"}


def _safe(raw: bytes):
    import defusedxml.ElementTree as DET
    from defusedxml import DefusedXmlException

    try:
        return DET.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, ValueError) as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xml_entities") from exc
    except SyntaxError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "draw.io no válido") from exc


class _Budget:
    """Lo gastado entre todas las páginas, y lo que el diagrama pide a internet."""

    def __init__(self) -> None:
        self.inflated = 0
        self.cells = 0
        self.icons = 0
        self.external: set[str] = set()
        self.fonts = False


def _model(diagram, budget: _Budget):
    """El mxGraphModel de una página: hijo directo o texto comprimido (Base64 de deflate sin cabecera y URL-encode).

    El Base64 se comprueba estricto, como el `atob` del visor (que fallaría y dejaría a Gotenberg esperando), y lo
    descomprimido de todas las páginas suma contra MAX_INFLATED (D-230)."""
    child = diagram.find("mxGraphModel")
    if child is not None:
        return child
    text = re.sub(r"\s+", "", diagram.text or "")
    if not text:
        return None
    try:
        data = base64.b64decode(text, validate=True)
        inflater = zlib.decompressobj(-15)
        left = MAX_INFLATED - budget.inflated
        inflated = inflater.decompress(data, left + 1)
        if len(inflated) > left or inflater.unconsumed_tail:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "Diagrama de más de 50 MB descomprimido")
        budget.inflated += len(inflated)
        xml = urllib.parse.unquote(inflated.decode("utf-8"))
    except (ValueError, zlib.error, UnicodeDecodeError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "página de draw.io ilegible") from exc
    return _safe(xml.encode("utf-8"))


def _icon(url: str, icons: Path, budget: _Budget) -> str | None:
    """El icono de la biblioteca de draw.io como `data:`; None si no es suyo o no está."""
    m = ICON_RE.fullmatch(url.strip())
    if not m:
        return None
    path = icons / urllib.parse.unquote(m.group(1))
    kind = ICON_MIME.get(path.suffix.lower().lstrip("."))
    if ".." in path.parts or kind is None or not path.is_file():
        return None
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    budget.icons += len(data)
    if budget.icons > MAX_ICONS:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "Demasiados iconos en el diagrama")
    return f"data:{kind};base64,{data}"


def _inline(model, icons: Path, budget: _Budget) -> None:
    """Pone dentro los iconos de draw.io y apunta lo que viene de internet, que no se puede cargar."""

    def image(url: str) -> str:
        if url.startswith("data:") or not url:
            return url
        found = _icon(html.unescape(url), icons, budget)
        if found is None:
            budget.external.add(url)
        return found or url

    for el in model.iter():
        style = el.get("style")
        if style and "image=" in style:
            # En un estilo el «;» separa claves: mxGraph espera los `data:` sin «;base64» y se lo pone él.
            el.set("style", STYLE_IMAGE_RE.sub(lambda m: "image=" + image(m.group(1)).replace(";base64,", ","), style))
        if style and "fontSource=" in style:
            budget.fonts = True
        for key in ("value", "label"):
            text = el.get(key)
            if text and "<img" in text.lower():
                el.set(key, HTML_IMAGE_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{image(m.group(3))}{m.group(2)}", text))


def scan(raw: bytes, icons: Path = Path("/opt/drawio")) -> tuple[list[tuple[str, str]], _Budget]:
    """([(nombre, XML)] de cada página, ya descomprimida y con sus iconos dentro; y lo que falta)."""
    import xml.etree.ElementTree as ET

    if len(raw) > MAX_BYTES:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>20")
    root = _safe(raw)
    diagrams = root.findall("diagram") if root.tag == "mxfile" else [root] if root.tag == "mxGraphModel" else []
    if not diagrams:
        raise ToolError(ErrorCode.CORRUPT_FILE, "drawio_empty")
    if len(diagrams) > MAX_PAGES:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"tool_pages:{len(diagrams)}>{MAX_PAGES}")
    budget = _Budget()
    out = []
    for i, d in enumerate(diagrams):
        model = d if d.tag == "mxGraphModel" else _model(d, budget)
        if model is None:  # una página que no se ha llegado a usar
            model = ET.fromstring('<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/></root></mxGraphModel>')
        budget.cells += sum(1 for _ in model.iter("mxCell"))
        if budget.cells > MAX_CELLS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"Más de {MAX_CELLS} elementos en el diagrama")
        _inline(model, icons, budget)
        out.append((d.get("name") or f"Página {i + 1}", ET.tostring(model, encoding="unicode")))
    return out, budget


def pages(raw: bytes) -> list[tuple[str, str]]:
    return scan(raw)[0]


# Se dibuja cada página con el visor y se espera a que esté entera: letras, fórmulas e imágenes. El tamaño es el del
# contenedor, que el visor ajusta a lo dibujado; entonces se escala (`papel`: a la hoja; si no, por `escala`).
SCRIPT = """(function(){
var c=JSON.parse(document.getElementById('cfg').textContent),tries=0,last='',calm=0,images=null;
// Si una página falla o no se dibuja en 60 s, `window.ready` se pone igualmente y el error sale como excepción sin
// capturar: Gotenberg (failOnConsoleExceptions) responde 409 en lugar de esperar hasta su límite (D-230).
function fail(m){window.ready=true;setTimeout(function(){throw new Error('drawio: '+m);},0);}
var boxes=c.pages.map(function(_,i){return document.getElementById('p'+i);});
try{c.pages.forEach(function(xml,i){
  new GraphViewer(boxes[i],mxUtils.parseXml(xml).documentElement,{highlight:'none',nav:false,lightbox:false,toolbar:null,
    border:c.border,'auto-fit':false,resize:false,'check-visible-state':false});});
}catch(e){fail('page');return;}
function pending(){
  if(boxes.some(function(b){return !b.querySelector('svg');}))return true;
  // Sin MathJax en 20 s, las fórmulas se quedan como se escribieron.
  if(c.math&&tries<400&&!(window.DrawioMathJax&&typeof DrawioMathJax.typeset==='function'))return true;
  if(!images){images=[];var seen={};
    document.querySelectorAll('svg image,img').forEach(function(n){
      var u=n.getAttribute('src')||n.getAttribute('href')||n.getAttribute('xlink:href');
      if(!u||seen[u])return;seen[u]=1;var im=new Image();im.src=u;images.push(im);});}
  if(images.some(function(im){return !im.complete;}))return true;
  var now=boxes.map(function(b){return b.offsetWidth+'x'+b.offsetHeight;}).join()+document.querySelectorAll('mjx-container').length;
  if(now!==last){last=now;calm=0;return true;}
  return ++calm<(c.math?6:2);
}
function place(){
  var css='';
  boxes.forEach(function(b,i){
    var s=b.querySelector('svg'),w=Math.max(b.offsetWidth,1),h=Math.max(b.offsetHeight,1),k,p;
    if(c.paper){
      p=c.paper.slice();if(c.turn==='horizontal'||(c.turn==='auto'&&w>h))p.reverse();
      var m=2*c.margin,room=[(p[0]-m)*c.mm-2,(p[1]-m)*c.mm-2];
      k=Math.min(room[0]/w,room[1]/h,c.fit?c.zoom:1);
      css+='@page p'+i+'{size:'+p[0]+'mm '+p[1]+'mm;margin:'+c.margin+'mm}#p'+i+'{page:p'+i+'}';
    }else{
      k=Math.min(c.scale,c.max/Math.max(w,h));
      css+='@page p'+i+'{size:'+(Math.ceil(w*k)+1)+'px '+(Math.ceil(h*k)+1)+'px;margin:0}#p'+i+'{page:p'+i+'}';
    }
    s.setAttribute('viewBox','0 0 '+w+' '+h);
    s.style.width=w*k+'px';s.style.height=h*k+'px';s.style.minWidth=s.style.minHeight='0';
    if(c.clear)s.style.backgroundColor='transparent';
    b.style.width=w*k+'px';b.style.height=h*k+'px';b.style.minWidth=b.style.minHeight='0';
  });
  var st=document.createElement('style');st.textContent=css;document.head.appendChild(st);
}
(function wait(){
  if(pending()){if(++tries>1200)fail('timeout');else setTimeout(wait,50);return;}
  place();requestAnimationFrame(function(){requestAnimationFrame(function(){window.ready=true;});});
})();
})();"""


def _uses_math(xmls: list[str]) -> bool:
    return any(re.search(r'<mxGraphModel[^>]*\bmath="1"', x) for x in xmls)


def _uses_stencils(xmls: list[str]) -> bool:
    return any("mxgraph." in x for x in xmls)


def page_html(xmls: list[str], *, paper: tuple[float, float] | None = None, turn: str = "auto", fit: bool = True, scale: float = 1,
              transparent: bool = False) -> bytes:
    """Una sección por página con el visor. Con `paper` (mm), cada una en su hoja; sin él, del tamaño del diagrama por `scale`.
    `window.ready` avisa a Gotenberg (waitForExpression) cuando todas están dibujadas."""
    config = {"pages": xmls, "border": BORDER, "math": _uses_math(xmls), "paper": paper, "turn": turn,
              "fit": fit, "margin": MARGIN_MM, "mm": MM_PX, "zoom": MAX_ZOOM, "scale": scale, "max": MAX_PNG_SIDE, "clear": transparent}
    sections = "".join(f'<section class="p" id="p{i}"></section>' for i in range(len(xmls)))
    page = (
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>diagrama</title>"
        f"<style>html,body{{margin:0;padding:0;background:{'transparent' if transparent else '#fff'}}}body{{width:max-content}}"
        ".p{break-after:page;overflow:hidden;position:relative;margin:0 auto}.p:last-child{break-after:auto}"
        "@media print{body{width:auto}}</style>"
        # DRAW_MATH_URL «.» es el MathJax que va al lado; el resto son sitios de los que no se carga nada.
        "<script>window.STENCIL_PATH='stencils';window.SHAPES_PATH='shapes';window.STYLE_PATH='styles';window.PROXY_URL='';"
        "window.DRAW_MATH_URL='.';window.GRAPH_IMAGE_PATH='img';</script>"
        "<script src=\"viewer.js\"></script>"
        f"{'<script src=' + chr(34) + STENCILS + chr(34) + '></script>' if _uses_stencils(xmls) else ''}</head><body>"
        # Dentro de <script> el texto no se decodifica: «<» como \u003c, para que el XML no pueda cerrar la etiqueta.
        f"{sections}<script type=\"application/json\" id=\"cfg\">{json.dumps(config).replace('<', chr(92) + 'u003c')}</script>"
        f"<script>{SCRIPT}</script></body></html>"
    )
    return page.encode("utf-8")


def _files(viewer: Path, xmls: list[str], page: bytes) -> list[tuple[str, bytes, str]]:
    """La página y lo que carga, todo al mismo nivel: el visor y, si el diagrama los usa, las formas y MathJax."""
    files = [("index.html", page, "text/html"), ("viewer.js", viewer.read_bytes(), "text/javascript")]
    for name, needed in ((STENCILS, _uses_stencils(xmls)), (MATHJAX, _uses_math(xmls))):
        if needed:
            files.append((name, viewer.with_name(name).read_bytes(), "text/javascript"))
    return files


def _outline(data: bytes, title: str, names: list[str]) -> bytes:
    """El título del PDF y, si hay varias páginas, un marcador con el nombre de cada una."""
    import pikepdf

    with pikepdf.open(io.BytesIO(data)) as pdf:
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            meta["dc:title"] = title
        pdf.docinfo["/Title"] = title
        if len(names) > 1 and len(pdf.pages) == len(names):
            with pdf.open_outline() as outline:
                outline.root.extend(pikepdf.OutlineItem(name, i) for i, name in enumerate(names))
        out = io.BytesIO()
        pdf.save(out)
    return out.getvalue()


def _viewer(ctx: ToolContext) -> Path:
    path = Path(ctx.settings.DRAWIO_VIEWER)
    if not path.is_file():
        raise ToolError(ErrorCode.ENGINE_FAILED, "visor de draw.io no instalado")
    return path


def _pdf(ctx: ToolContext, viewer: Path, name: str, drawn: list[tuple[str, str]]) -> dict:
    o = ctx.options
    paper = gotenberg.PAPER_MM.get(o.papel)
    xmls = [xml for _, xml in drawn]
    page = page_html(xmls, paper=paper, turn=o.orientacion, fit=o.ajustar)
    fields = {**gotenberg.page_fields(o.papel, "vertical", MARGIN_MM, True, tamano_css=True), **WAIT}
    data = gotenberg.chromium_html_files(ctx.settings.GOTENBERG_URL, _files(viewer, xmls, page), fields,
                                         conflict_error=ErrorCode.CORRUPT_FILE)
    out_name = derived_name(name, "", "pdf")
    dst = ctx.output(out_name)
    dst.write_bytes(_outline(data, Path(name).stem, [title for title, _ in drawn]))
    return {"path": str(dst), "name": out_name, "note": None}


def _pngs(ctx: ToolContext, viewer: Path, name: str, drawn: list[tuple[str, str]]) -> list[dict]:
    o = ctx.options
    # Ventana mínima y sin recorte: la captura es de la página entera, que mide lo que el diagrama.
    fields = {"width": "16", "height": "16", "clip": "false", "format": "png", "omitBackground": str(o.transparente).lower(), **WAIT}
    out, used = [], set()
    for i, (title, xml) in enumerate(drawn):
        page = page_html([xml], scale=o.escala, transparent=o.transparente)
        png = gotenberg.chromium_screenshot_files(ctx.settings.GOTENBERG_URL, _files(viewer, [xml], page), fields,
                                                  conflict_error=ErrorCode.CORRUPT_FILE)
        suffix = "" if len(drawn) == 1 else "-" + (re.sub(r"[^\w.-]+", "_", title).strip("._")[:60] or str(i + 1))
        if suffix in used:  # dos páginas con el mismo nombre
            suffix += f"-{i + 1}"
        used.add(suffix)
        out_name = derived_name(name, suffix, "png")
        dst = ctx.output(out_name)
        dst.write_bytes(png)
        out.append({"path": str(dst), "name": out_name, "note": None})
    return out


def run(ctx: ToolContext) -> list[dict]:
    t = NOTES.get(ctx.locale, NOTES["es"])
    viewer = _viewer(ctx)
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        drawn, missing = scan(inp.path.read_bytes(), viewer.parent)
        made = [_pdf(ctx, viewer, inp.name, drawn)] if ctx.tool == "drawio-a-pdf" else _pngs(ctx, viewer, inp.name, drawn)
        notes = [t["pages"].format(n=len(drawn))]
        if missing.external:
            notes.append(t["external"].format(n=len(missing.external)))
        if missing.fonts:
            notes.append(t["fonts"])
        made[0]["note"] = " ".join(notes)
        outputs += made
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")
