"""Un SVG tal como lo exportan los programas de dibujo, en uno que svgelements entienda bien antes de extruirlo.

svgelements dibuja las máscaras y las puntas de flecha como si fueran formas, y los `<symbol>` y `<svg>` interiores fuera
de sitio y sin su escala. Aquí se quita lo que un navegador no pinta y los símbolos se copian donde se usan.
"""
from __future__ import annotations

import copy
import re

from lxml import etree

from core.errors import ErrorCode, ToolError

SVG = "http://www.w3.org/2000/svg"
XLINK = "{http://www.w3.org/1999/xlink}href"
NOT_PAINTED = {"mask", "marker", "pattern", "clipPath", "filter", "metadata", "foreignObject", "script", "symbol"}
MAX_ELEMENTS = 200_000
MAX_ENTITY = 512
UNITS = {"": 1.0, "px": 1.0, "pt": 4 / 3, "pc": 16.0, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96.0}
NUMBER = re.compile(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-z%]*)\s*", re.IGNORECASE)


def parse(data: bytes):
    """La raíz, sin nada externo. Un DOCTYPE normal vale (lo ponen Illustrator, Inkscape y CorelDRAW), y las entidades solo si
    son textos cortos sin otras dentro, como las que Illustrator usa para los espacios de nombres."""
    doctype = b"<!doctype" in data[:65536].lower()
    try:
        root = etree.fromstring(data, etree.XMLParser(resolve_entities="internal", no_network=True, load_dtd=False,
                                                      remove_comments=True, remove_pis=True, huge_tree=not doctype))
    except etree.XMLSyntaxError as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS if b"<!entity" in data[:65536].lower() else ErrorCode.CORRUPT_FILE,
                        "xml_entities" if b"<!entity" in data[:65536].lower() else "SVG ilegible") from exc
    dtd = root.getroottree().docinfo.internalDTD
    if dtd is not None and any(e.content is None or "&" in e.content or len(e.content) > MAX_ENTITY for e in dtd.iterentities()):
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xml_entities")
    if etree.QName(root).localname != "svg":
        raise ToolError(ErrorCode.CORRUPT_FILE, "SVG ilegible")
    return root


def _local(element) -> str:
    return etree.QName(element).localname


def _length(text: str | None, full: float) -> float | None:
    """Una longitud en unidades del dibujo; los porcentajes, de `full`."""
    m = NUMBER.fullmatch(text or "")
    if m is None:
        return None
    return float(m[1]) * (full / 100 if m[2] == "%" else UNITS.get(m[2].lower(), 1.0))


def _style(element, name: str) -> str | None:
    """Una propiedad del propio elemento: la de `style` manda sobre el atributo."""
    m = re.search(rf"(?:^|;)\s*{name}\s*:\s*([^;!]+)", element.get("style", ""))
    return (m[1] if m else element.get(name) or "").strip() or None


def _box(element) -> list[float] | None:
    values = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", element.get("viewBox", ""))]
    return values if len(values) == 4 and values[2] > 0 and values[3] > 0 else None


def _fit(box: list[float], width: float, height: float, align: str) -> str:
    """La transformación de un `viewBox` a su ventana, con su `preserveAspectRatio`."""
    sx, sy = width / box[2], height / box[3]
    x = y = 0.0
    if "none" not in align:
        sx = sy = max(sx, sy) if "slice" in align else min(sx, sy)
        x = (width - box[2] * sx) * (0.0 if "xMin" in align else 1.0 if "xMax" in align else 0.5)
        y = (height - box[3] * sy) * (0.0 if "YMin" in align else 1.0 if "YMax" in align else 0.5)
    return f"translate({x:.9g} {y:.9g}) scale({sx:.9g} {sy:.9g}) translate({-box[0]:.9g} {-box[1]:.9g})"


def _viewport(source, placed, view: tuple[float, float]):
    """Un `<g>` con lo de dentro de un `<symbol>` o un `<svg>` interior, colocado y a escala. `placed` es quien da las
    medidas: el `<use>` o el propio `<svg>`."""
    group = etree.Element(f"{{{SVG}}}g")
    for key, value in placed.attrib.items():
        if key not in ("x", "y", "width", "height", "href", XLINK, "viewBox", "preserveAspectRatio", "id"):
            group.set(key, value)
    moves = [f"translate({_length(placed.get('x'), view[0]) or 0:.9g} {_length(placed.get('y'), view[1]) or 0:.9g})"]
    box = _box(source)
    if box is not None:
        width = _length(placed.get("width") or source.get("width") or "100%", view[0]) or 0.0
        height = _length(placed.get("height") or source.get("height") or "100%", view[1]) or 0.0
        moves.append(_fit(box, width, height, source.get("preserveAspectRatio", "xMidYMid")))
    group.set("transform", " ".join([placed.get("transform", ""), *moves]).strip())
    return group


def prepare(data: bytes) -> tuple[bytes, bool]:
    """(el SVG listo para svgelements, si tiene textos que no se van a extruir)."""
    root = parse(data)
    for element in list(root.iter()):
        if not isinstance(element.tag, str) or etree.QName(element).namespace not in (None, SVG):
            if element.getparent() is not None and element is not root:
                _remove(element)  # datos propios de Illustrator o Inkscape
            continue
        for key in [k for k in element.attrib if k.startswith("{") and k != XLINK]:
            del element.attrib[key]
    box = _box(root)
    view = (box[2], box[3]) if box else (_length(root.get("width"), 100.0) or 100.0, _length(root.get("height"), 100.0) or 100.0)
    ids = {e.get("id"): e for e in root.iter() if e.get("id")}
    budget = MAX_ELEMENTS
    for _depth in range(8):  # símbolos que usan otros símbolos
        uses = [(u, ids.get((u.get("href") or u.get(XLINK) or "").strip().removeprefix("#"))) for u in root.iter(f"{{{SVG}}}use", "use")]
        uses = [(u, s) for u, s in uses if s is not None and _local(s) == "symbol" and not any(a is s for a in u.iterancestors())]
        if not uses:
            break
        for use, symbol in uses:
            budget -= sum(1 for _ in symbol.iter())
            if budget < 0:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, "gen_too_complex")
            group = _viewport(symbol, use, view)
            group.extend(copy.deepcopy(child) for child in symbol)
            use.getparent().replace(use, group)
    for inner in [e for e in root.iter(f"{{{SVG}}}svg", "svg") if e is not root]:
        group = _viewport(inner, inner, view)
        group.extend(list(inner))
        inner.getparent().replace(inner, group)
    text = False
    for element in list(root.iter()):
        if element is root or element.getparent() is None:
            continue
        opacity = _style(element, "opacity")
        if _local(element) in NOT_PAINTED or (opacity is not None and _length(opacity, 1.0) == 0):
            _remove(element)
        elif _local(element) == "text" and "".join(element.itertext()).strip() and _style(element, "display") != "none":
            text = True
    return etree.tostring(root, encoding="utf-8"), text


def _remove(element) -> None:
    element.getparent().remove(element)
