"""Publicaciones de Publisher (PUB) antes de pasarlas a PDF (7.3, D-405).

LibreOffice lee los PUB, pero pierde tres cosas que Publisher hace y que en un boletín o un folleto se ven a la primera:

1. Un cuadro de texto tiene un tamaño fijo. LibreOffice lo estira hasta que cabe el texto, y tapa lo de debajo.
2. Un artículo sigue de un cuadro a otro. LibreOffice repite el artículo entero en cada cuadro.
3. El texto rodea las fotos. LibreOffice lo deja debajo.

Se abre el PUB con el LibreOffice del worker, que lo guarda como dibujo en XML; aquí se devuelve a cada cuadro su tamaño, se
reparte el texto y se pide que se encoja el que no quepa. El PDF lo hace Gotenberg con ese dibujo.
"""
from __future__ import annotations

import copy
import re
from bisect import bisect_right
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path

from lxml import etree

from core.errors import ErrorCode, ToolError

ODF = "urn:oasis:names:tc:opendocument:xmlns:"
DRAW, SVG, TEXT, STYLE = (f"{{{ODF}{name}:1.0}}" for name in ("drawing", "svg-compatible", "text", "style"))
FO = f"{{{ODF}xsl-fo-compatible:1.0}}"
MAX_FRAMES = 2000
MAX_AROUND = 40  # cosas que se rodean en un cuadro, las más grandes
MIN_STORY = 60  # letras: por debajo, dos cuadros con el mismo texto son dos rótulos iguales
MIN_WIDTH, MIN_HEIGHT = 2.0, 0.8  # cm: un hueco más pequeño junto a una foto no se usa
PAGE_NUMBER = re.compile(r"(?:p[aá]g(?:e|ina|\.)?\s*)?#\s*", re.IGNORECASE)
# Anchos de Helvetica, en milésimas, del espacio a la tilde. Bastan: lo que se desvíen lo corrige el encogido de LibreOffice.
WIDTHS = (278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, *[556] * 10, 278, 278, 584, 584, 584, 556,
          1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667,
          667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556,
          333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584)
NARROW = re.compile(r"cond|narrow|compress|agency", re.IGNORECASE)
SERIF = re.compile(r"times|garamond|goudy|perpetua|roman|serif|bell|calisto|bodoni|baskerville|gill|tw cen|calibri|corbel|candara", re.IGNORECASE)


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float


@dataclass
class Frame:
    element: etree._Element
    page: int
    box: Box  # el de Publisher, no el estirado
    pad_x: float = 0.0
    pad_y: float = 0.0
    holes: list[Box] = field(default_factory=list)  # donde puede ir el texto, de arriba abajo


@dataclass
class Paragraph:
    chars: list[float]  # ancho de cada letra, en cm
    spaces: list[int]  # tras qué letras se puede cortar la línea
    line: float  # alto de línea, en cm
    extra: float  # espacio antes y después
    indent: float
    start: int  # posición de la primera letra en el cuadro


def cm(value: str | None, default: float = 0.0) -> float:
    match = re.fullmatch(r"(-?[\d.]+)(cm|mm|in|pt)", value or "")
    return float(match[1]) * {"cm": 1.0, "mm": 0.1, "in": 2.54, "pt": 2.54 / 72}[match[2]] if match else default


def _put(element: etree._Element, box: Box) -> None:
    for name, value in (("x", box.x), ("y", box.y), ("width", box.w), ("height", box.h)):
        element.set(SVG + name, f"{value:.3f}cm")


class Styles:
    def __init__(self, root: etree._Element) -> None:
        self.by_name = {(s.get(STYLE + "family"), s.get(STYLE + "name")): s for s in root.iter(STYLE + "style")}

    def get(self, family: str, name: str | None, properties: str, attribute: str) -> str | None:
        """El valor de una propiedad, en el estilo o en los que hereda."""
        for _ in range(12):
            style = self.by_name.get((family, name))
            if style is None:
                return None
            found = style.find(STYLE + properties)
            if found is not None and found.get(attribute) is not None:
                return found.get(attribute)
            name = style.get(STYLE + "parent-style-name")
        return None


def _is_char(element: etree._Element) -> int:
    """Letras que vale un elemento vacío del texto: varios espacios, un tabulador o un salto de línea."""
    if element.tag == TEXT + "s":
        return max(1, min(int(element.get(TEXT + "c") or 1), 1000)) if (element.get(TEXT + "c") or "1").isdigit() else 1
    return 1 if element.tag in (TEXT + "tab", TEXT + "line-break") else 0


def _length(element: etree._Element) -> int:
    return _is_char(element) or len(element.text or "") + sum(_length(child) + len(child.tail or "") for child in element)


def _cut(element: etree._Element, start: int, end: int) -> etree._Element | None:
    """Copia de un trozo de texto con solo sus letras de `start` a `end`, sin perder el formato."""
    if _is_char(element):
        return copy.copy(element) if start <= 0 < end else None
    out = etree.Element(element.tag, dict(element.attrib), nsmap=element.nsmap)
    text = element.text or ""
    out.text, at = text[max(0, start):max(0, end)], len(text)
    for child in element:
        size, tail = _length(child), child.tail or ""
        piece = _cut(child, start - at, end - at) if at < end and at + size > start else None
        at += size
        rest = tail[max(0, start - at):max(0, end - at)]
        at += len(tail)
        if piece is not None:
            piece.tail = rest
            out.append(piece)
        elif len(out):
            out[-1].tail = (out[-1].tail or "") + rest
        else:
            out.text += rest
    return out


def _paragraphs(text_box: etree._Element, styles: Styles) -> list[Paragraph]:
    found, at = [], 0
    for p in text_box.iter(TEXT + "p", TEXT + "h"):
        name = p.get(TEXT + "style-name")
        chars: list[float] = []
        spaces: list[int] = []
        tallest = 0.0

        def add(text: str, span: str | None) -> None:
            nonlocal tallest
            size = cm(styles.get("text", span, "text-properties", FO + "font-size"), 0) \
                or cm(styles.get("paragraph", name, "text-properties", FO + "font-size"), 18 * 2.54 / 72)
            font = styles.get("text", span, "text-properties", STYLE + "font-name") or ""
            bold = styles.get("text", span, "text-properties", FO + "font-weight") == "bold"
            scale = size / 1000 * (0.82 if NARROW.search(font) else 0.92 if SERIF.search(font) else 1.0) * (1.08 if bold else 1.0)
            tallest = max(tallest, size)
            for char in text:
                if char in " \t\n":
                    spaces.append(len(chars))
                chars.append((WIDTHS[ord(char) - 32] if 32 <= ord(char) < 127 else 1000 if ord(char) > 0x2E80 else 556) * scale)

        def walk(element: etree._Element, span: str | None) -> None:
            add(element.text or "", span)
            for child in element:
                inner = child.get(TEXT + "style-name") if child.tag == TEXT + "span" else span
                add(" " * _is_char(child), inner) if _is_char(child) else walk(child, inner)
                add(child.tail or "", span)

        walk(p, None)
        prop = lambda attribute: styles.get("paragraph", name, "paragraph-properties", attribute)
        spacing = prop(FO + "line-height") or "100%"
        height = (tallest or cm(styles.get("paragraph", name, "text-properties", FO + "font-size"), 0.35)) * 1.22
        height = height * float(spacing[:-1]) / 100 if re.fullmatch(r"\d+(\.\d+)?%", spacing) else cm(spacing, height)
        found.append(Paragraph(chars, spaces, max(height, 0.05), cm(prop(FO + "margin-top")) + cm(prop(FO + "margin-bottom")),
                               max(0.0, cm(prop(FO + "margin-left"))) + max(0.0, cm(prop(FO + "margin-right"))), at))
        at += len(chars)
    return found


def _lines(p: Paragraph, first: int, width: float) -> int:
    """Dónde acaba la línea que empieza en la letra `first`."""
    used, end = 0.0, first
    while end < len(p.chars) and used + p.chars[end] <= width:
        used += p.chars[end]
        end += 1
    if end >= len(p.chars):
        return len(p.chars)
    at = bisect_right(p.spaces, end) - 1
    return p.spaces[at] + 1 if at >= 0 and p.spaces[at] >= first else max(end, first + 1)


def flow(paragraphs: list[Paragraph], holes: list[tuple[float, float]], scale: float = 1.0) -> tuple[list[int], bool]:
    """Reparte el texto por los huecos (ancho, alto), con la letra a `scale`. Devuelve en qué letra acaba cada uno y si cabe."""
    ends, hole, used = [], 0, 0.0
    for p in paragraphs:
        first = 0
        while True:
            line, extra = p.line * scale, p.extra * scale if first == 0 and used else 0.0
            if used + extra + line > holes[hole][1] + 0.01 and used:
                ends.append(p.start + first)
                hole, used = hole + 1, 0.0
                if hole == len(holes):
                    return ends, False
                continue
            used += extra + line
            first = _lines(p, first, max(0.3, holes[hole][0] - p.indent) / scale)
            if first >= len(p.chars):
                break
    total = paragraphs[-1].start + len(paragraphs[-1].chars)
    return ends + [total] * (len(holes) - len(ends)), True


def _fit(paragraphs: list[Paragraph], holes: list[tuple[float, float]]) -> tuple[list[int], float]:
    """El reparto con la letra más grande con la que cabe todo: así se encogen por igual los cuadros de un artículo."""
    ends, fits = flow(paragraphs, holes)
    low, high = 0.25, 1.0
    if fits:
        return ends, 1.0
    for _ in range(7):
        middle = (low + high) / 2
        ends, fits = flow(paragraphs, holes, middle)
        low, high = (middle, high) if fits else (low, middle)
    ends, fits = flow(paragraphs, holes, low)
    total = paragraphs[-1].start + len(paragraphs[-1].chars)
    return ends if fits else [*(ends + [total] * len(holes))[:len(holes) - 1], total], low


def holes_around(box: Box, pictures: list[Box]) -> list[Box]:
    """Los trozos del cuadro que dejan libres las fotos, de arriba abajo. Una foto que lo tapa casi entero es su fondo."""
    blocks = []
    for p in pictures:
        left, right = max(box.x, p.x), min(box.x + box.w, p.x + p.w)
        top, bottom = max(box.y, p.y), min(box.y + box.h, p.y + p.h)
        if right - left > 0.2 and bottom - top > 0.2 and (right - left) * (bottom - top) < 0.7 * box.w * box.h:
            blocks.append((left, top, right, bottom))
    blocks = sorted(blocks, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))[-MAX_AROUND:]
    edges = sorted({box.y, box.y + box.h, *(b[1] for b in blocks), *(b[3] for b in blocks)})
    found: list[Box] = []
    for top, bottom in pairwise(edges):
        taken = sorted((b[0], b[2]) for b in blocks if b[1] < bottom - 0.01 and b[3] > top + 0.01)
        gaps, at = [], box.x
        for left, right in taken:
            gaps.append((at, left))
            at = max(at, right)
        gaps.append((at, box.x + box.w))
        left, right = max(gaps, key=lambda gap: gap[1] - gap[0])
        if right - left < min(MIN_WIDTH, box.w):
            continue
        last = found[-1] if found else None
        if last and abs(last.x - left) < 0.05 and abs(last.x + last.w - right) < 0.05 and abs(last.y + last.h - top) < 0.05:
            found[-1] = replace(last, h=bottom - last.y)
        else:
            found.append(Box(left, top, right - left, bottom - top))
    return [hole for hole in found if hole.h >= MIN_HEIGHT] or [box]


def _reading_order(frames: list[Frame]) -> list[Frame]:
    """Por páginas; en cada una, por filas de cuadros a la misma altura y de izquierda a derecha."""
    ordered: list[Frame] = []
    for frame in sorted(frames, key=lambda f: (f.page, f.box.y)):
        row = [f for f in ordered if f.page == frame.page and f.box.y + f.box.h / 2 > frame.box.y]
        at = next((ordered.index(f) for f in row if f.box.x > frame.box.x), len(ordered))
        ordered.insert(at, frame)
    return ordered


def _frames(page: etree._Element, number: int, styles: Styles) -> list[Frame]:
    found = []
    for element in page.iter(DRAW + "frame"):
        text_box = element.find(DRAW + "text-box")
        if text_box is None or not _length(text_box) or element.get(DRAW + "transform"):
            continue
        style = element.get(DRAW + "style-name")
        prop = lambda attribute: styles.get("graphic", style, "graphic-properties", attribute)
        x, y, w, h = (cm(element.get(SVG + name)) for name in ("x", "y", "width", "height"))
        pad_y = cm(prop(FO + "padding-top")) + cm(prop(FO + "padding-bottom"))
        height = cm(prop(FO + "min-height")) + pad_y if prop(FO + "min-height") else h
        if 0.1 < height < h:
            y += {"middle": (h - height) / 2, "bottom": h - height}.get(prop(DRAW + "textarea-vertical-align") or "", 0.0)
            h = height
        found.append(Frame(element, number, Box(x, y, w, h), cm(prop(FO + "padding-left")) + cm(prop(FO + "padding-right")), pad_y))
    return found


def _pictures(page: etree._Element, styles: Styles) -> list[tuple[etree._Element, Box]]:
    found = []
    for element in page.iter(DRAW + "polygon", DRAW + "path", DRAW + "frame", DRAW + "rect", DRAW + "custom-shape"):
        fill = styles.get("graphic", element.get(DRAW + "style-name"), "graphic-properties", DRAW + "fill")
        if (fill == "bitmap" or element.find(DRAW + "image") is not None) and element.get(SVG + "x"):
            found.append((element, Box(*(cm(element.get(SVG + name)) for name in ("x", "y", "width", "height")))))
    return found


def _pour(frames: list[Frame], styles: Styles) -> None:
    """Reparte el texto del primer cuadro por los huecos de todos y quita los que se quedan sin nada."""
    source = copy.deepcopy(frames[0].element.find(DRAW + "text-box"))
    paragraphs = _paragraphs(source, styles)
    holes = [(frame, hole) for frame in frames for hole in frame.holes]
    ends, _ = _fit(paragraphs, [(hole.w - frame.pad_x, hole.h - frame.pad_y) for frame, hole in holes])
    start, placed = 0, None
    for (frame, hole), end in zip(holes, ends, strict=True):
        element = frame.element
        if placed is not None and placed[0] is frame:  # el segundo hueco de un mismo cuadro es un cuadro nuevo, a continuación
            element = copy.deepcopy(frame.element)
            placed[1].addnext(element)
        placed = (frame, element)
        piece = (_cut(source, start, end) if end > start else None)
        piece = etree.Element(source.tag) if piece is None else piece
        for edge in (0, -1):  # el corte deja vacío el párrafo que acababa o empezaba justo ahí
            while len(piece) > 1 and not _length(piece[edge]):
                piece.remove(piece[edge])
        element.replace(element.find(DRAW + "text-box"), piece)
        _put(element, hole)
        start = end


def _number_pages(frame: Frame) -> None:
    """Publisher guarda el número de página como «#»: en un cuadro que no dice otra cosa, se pone el que es."""
    text_box = frame.element.find(DRAW + "text-box")
    if PAGE_NUMBER.fullmatch("".join(text_box.itertext()).strip()):
        for element in text_box.iter():
            if element.text and "#" in element.text:
                element.text = element.text.replace("#", str(frame.page))


def arrange(root: etree._Element) -> None:
    styles = Styles(root)
    for element in root.iter(TEXT + "p", TEXT + "h", DRAW + "text-box", TEXT + "list", TEXT + "list-item"):
        if element.tag not in (TEXT + "p", TEXT + "h"):  # la sangría del XML no es texto
            element.text = None
            for child in element:
                child.tail = None
    pages = list(root.iter(DRAW + "page"))
    stories: dict[bytes, list[Frame]] = {}
    frames: list[Frame] = []
    for number, page in enumerate(pages, 1):
        here = _frames(page, number, styles)
        frames += here
        if len(frames) > MAX_FRAMES:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "La publicación tiene demasiados cuadros de texto")
        order = {element: at for at, element in enumerate(page.iter())}
        keys = [etree.tostring(frame.element.find(DRAW + "text-box"), with_tail=False) for frame in here]
        # Aparta el texto lo que tiene encima, que va detrás en el dibujo: una foto, su pie o un título.
        things = [(order[element], None, box) for element, box in _pictures(page, styles)] \
            + [(order[frame.element], key, frame.box) for frame, key in zip(here, keys, strict=True)]
        for frame, key in zip(here, keys, strict=True):
            frame.holes = holes_around(frame.box, [box for at, other, box in things if at > order[frame.element] and other != key])
            stories.setdefault(key, []).append(frame)
    for frame in frames:
        _number_pages(frame)
    for story in stories.values():
        text_box = story[0].element.find(DRAW + "text-box")
        paragraphs = _paragraphs(text_box, styles)
        # Ocho tarjetas iguales en una hoja también repiten el texto, pero en cada una cabe entero.
        alone = all(flow(paragraphs, [(f.box.w - f.pad_x, f.box.h - f.pad_y)], 0.8)[1] for f in story)
        if len(story) > 1 and not alone and _length(text_box) >= MIN_STORY:
            by_page = [[f for f in story if f.page == number] for number in sorted({f.page for f in story})]
            # Si cabe entero en los cuadros de cada página, no es un artículo que sigue en otra: está repetido.
            whole = all(flow(paragraphs, [(h.w - f.pad_x, h.h - f.pad_y) for f in group for h in f.holes], 0.8)[1] for group in by_page)
            for group in by_page if whole else [story]:
                _pour(_reading_order(group), styles)
            continue
        for frame in story:
            if len(frame.holes) > 1 or frame.holes[0] != frame.box:
                _pour([frame], styles)
            else:
                _put(frame.element, frame.box)
    used = {frame.element.get(DRAW + "style-name") for frame in frames}
    for (family, name), style in styles.by_name.items():
        properties = style.find(STYLE + "graphic-properties")
        if family == "graphic" and name in used and properties is not None:
            properties.attrib.pop(FO + "min-height", None)
            properties.set(DRAW + "auto-grow-height", "false")
            properties.set(DRAW + "fit-to-size", "shrink-to-fit")
    for page in reversed(pages[1:]):  # LibreOffice añade al final una página sin nada en los PUB de 98 y 2000
        if len(page):
            break
        page.getparent().remove(page)


def prepare_publisher(src: Path, dst: Path) -> Path:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, remove_comments=True)
    tree = etree.parse(str(src), parser)
    arrange(tree.getroot())
    tree.write(str(dst), encoding="utf-8", xml_declaration=True)
    return dst
