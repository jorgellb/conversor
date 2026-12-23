"""Arreglos del documento de Docling antes de escribirlo: orden de lectura, párrafos fundidos y títulos perdidos.

Docling reconoce bien los bloques de una página, pero:

- deja al final lo que está arriba a la derecha (la fecha y el destinatario de una carta, el número de una factura) y a
  veces el título de un contrato;
- junta en un solo párrafo los que no llevan un espacio claro entre ellos (las diez cláusulas de un contrato).

`reading_order` recoloca los bloques por su sitio: de arriba abajo, y por columnas solo donde de verdad las hay; ante la
duda, el orden de Docling. `paragraph_breaks` separa los párrafos por el hueco, la sangría o la línea que acaba antes de
tiempo. Lo aprovechan Word, ODT, RTF, HTML, EPUB, Markdown y copiar-de-pdf.
"""
from __future__ import annotations

import logging
import re
import statistics
from dataclasses import dataclass
from pathlib import Path

from tools.convert.letras import Line, PdfText, matched

log = logging.getLogger("worker")

GUTTER = 8.0  # hueco mínimo entre dos columnas, en puntos
ONE_LINE = 20.0  # un bloque más bajo es de una línea
END = re.compile(r"[.:;!?…»”)]$")
CAPTION = re.compile(r"(?:figura|fig\.|gráfic[oa]|ilustración|imagen|tabla|cuadro|figure|table|chart)\s+\d+(?:[.:)\s-]|$)", re.I)
OPENING = "¿¡«“\"'([{"


@dataclass(frozen=True, slots=True)
class Box:
    l: float
    b: float
    r: float
    t: float
    ref: int  # posición en el orden de Docling


# --- Orden de lectura ----------------------------------------------------------------------------------------------


def _bands(boxes: list[Box]) -> list[list[Box]]:
    """Franjas horizontales de la página: entre dos cabe una línea recta sin cortar ningún bloque."""
    out: list[list[Box]] = []
    bottom = 0.0
    for box in sorted(boxes, key=lambda x: -x.t):
        if out and box.t > bottom + min(3.0, 0.25 * (box.t - box.b)):
            out[-1].append(box)
            bottom = min(bottom, box.b)
        else:
            out.append([box])
            bottom = box.b
    return out


def _gutter(band: list[Box]) -> tuple[list[Box], list[Box]] | None:
    """Parte una franja por su primer hueco vertical."""
    ordered = sorted(band, key=lambda x: x.l)
    edge = ordered[0].r
    for i, box in enumerate(ordered[1:], 1):
        if box.l - edge >= GUTTER:
            return ordered[:i], ordered[i:]
        edge = max(edge, box.r)
    return None


def _sides(band: list[Box], left: list[Box], right: list[Box]) -> tuple[list[Box], list[Box]] | None:
    """La franja repartida entre las dos columnas, o None si algo cruza el hueco."""
    inner, outer = max(x.r for x in left), min(x.l for x in right)
    new_left = [x for x in band if x.r <= outer - GUTTER / 2]
    new_right = [x for x in band if x.l >= inner + GUTTER / 2 and x not in new_left]
    if len(new_left) + len(new_right) != len(band):
        return None
    if max((x.r for x in new_left), default=inner) + GUTTER / 2 > min((x.l for x in new_right), default=outer):
        return None
    return new_left, new_right


def _extent(boxes: list[Box]) -> float:
    return max(x.t for x in boxes) - min(x.b for x in boxes)


def _rows(bands: list[tuple[list[Box], list[Box]]]) -> bool:
    """Si son etiquetas con su valor al lado («Fecha:   15/12/2026»): se leen por filas, no por columnas."""
    both = [(left, right) for left, right in bands if left and right]
    return len(both) >= 2 and len(both) == len(bands) and all(
        len(left) == 1 and left[0].t - left[0].b < ONE_LINE and abs(left[0].t - max(x.t for x in right)) < 4 for left, right in both)


def reading_order(boxes: list[Box]) -> list[int]:
    """Los bloques de una página en orden de lectura."""
    out: list[int] = []
    bands = _bands(boxes)
    i = 0
    while i < len(bands):
        split = _gutter(bands[i]) if len(bands[i]) > 1 else None
        if split is None:
            out += [x.ref for x in sorted(bands[i], key=lambda x: x.ref)]
            i += 1
            continue
        left, right = split
        used = [split]
        for band in bands[i + 1:]:
            sides = _sides(band, left, right)
            if sides is None:
                break
            left, right = left + sides[0], right + sides[1]
            used.append(sides)
        # Lo que sigue solo a la izquierda es de su columna si es un texto de varias líneas o si la derecha también es
        # alta; una fecha o un destinatario arriba a la derecha no convierten en columna el resto de la carta.
        last = max(k for k, sides in enumerate(used) if sides[1])
        tail = [x for sides in used[last + 1:] for x in sides[0]]
        column = _extent(right) >= 0.4 * _extent(left) or any(x.t - x.b >= ONE_LINE for x in tail)
        if tail and not (column and used[last][0]):
            used = used[: last + 1]
        if _rows(used):
            for band_left, band_right in used:
                out += reading_order(band_left) + reading_order(band_right)
        else:
            out += reading_order([x for sides in used for x in sides[0]]) + reading_order([x for sides in used for x in sides[1]])
        i += len(used)
    return out


def _box(node, doc, page_no: int | None = None) -> tuple[int, tuple[float, float, float, float]] | None:
    """Página y recuadro de un bloque; el de un grupo, el que ocupan sus partes en su primera página."""
    prov = getattr(node, "prov", None)
    if prov:
        if page_no is not None and prov[0].page_no != page_no:
            return None
        box = prov[0].bbox.to_bottom_left_origin(page_height=doc.pages[prov[0].page_no].size.height)
        return prov[0].page_no, (box.l, box.b, box.r, box.t)
    found = None
    for ref in getattr(node, "children", []):
        child = _box(ref.resolve(doc), doc, page_no)
        if child is None:
            continue
        page, (l, b, r, t) = child
        if found is None:
            page_no, found = page, (l, b, r, t)
        elif t > found[3] + ONE_LINE:
            break  # sigue en otra columna
        else:
            found = min(l, found[0]), min(b, found[1]), max(r, found[2]), max(t, found[3])
    return None if found is None else (page_no, found)


def reorder(doc, node) -> None:
    """Recoloca los hijos de un nodo, cada página por su cuenta. Lo que no tiene sitio sigue al bloque anterior."""
    pages: dict[int, list[Box]] = {}
    after: dict[int, list[int]] = {}
    previous = -1
    for i, ref in enumerate(node.children):
        found = _box(ref.resolve(doc), doc)
        if found is None:
            after.setdefault(previous, []).append(i)
            continue
        page, (l, b, r, t) = found
        pages.setdefault(page, []).append(Box(l, b, r, t, i))
        previous = i
    order = list(after.get(-1, []))
    for page in sorted(pages):
        size = doc.pages[page].size
        backdrop = [x.ref for x in pages[page] if (x.r - x.l) * (x.t - x.b) > 0.6 * size.width * size.height]
        for i in backdrop + reading_order([x for x in pages[page] if x.ref not in backdrop]):
            order += [i, *after.get(i, [])]
    if order != list(range(len(node.children))) and sorted(order) == list(range(len(node.children))):
        node.children = [node.children[i] for i in order]


# --- Párrafos ------------------------------------------------------------------------------------------------------


def _starts(line: Line) -> bool:
    """Si la línea puede empezar un párrafo: mayúscula, cifra, viñeta o signo de apertura."""
    first = line.chars[0].text
    return not first.isalpha() or not first.islower()


def paragraph_breaks(lines: list[Line], edge: float = 0.0) -> list[int]:
    """Líneas (desde 1) que empiezan un párrafo nuevo. `edge`: hasta dónde podría llegar el texto en ese sitio."""
    if len(lines) < 2:
        return []
    # Una dirección o unos datos: casi todas las líneas acaban mucho antes de lo que podrían y todas empiezan de nuevo.
    fits = [edge - a.r > b.first_word() + 0.1 * (edge - a.l) for a, b in zip(lines, lines[1:], strict=False)]
    if all(_starts(line) for line in lines[1:]) and sum(fits) >= 2 / 3 * len(fits):
        return list(range(1, len(lines)))
    heights = [(x.chars[0].b + x.chars[0].t) / 2 for x in lines]  # por su principio: un escaneo puede estar torcido
    pitches = [max(0.0, a - b) for a, b in zip(heights, heights[1:], strict=False)]
    size = statistics.median(line.size for line in lines)
    usual = min((p for p in pitches if p > 0.8 * size), default=1.2 * size)
    left = statistics.median_low([line.l for line in lines])
    right = max(line.r for line in lines)
    out = []
    for i, (line, following) in enumerate(zip(lines, lines[1:], strict=False)):
        ended, starts = bool(END.search(line.chars[-1].text)), _starts(following)
        gap = pitches[i] > max(1.25 * usual, usual + 2) or pitches[i] > 1.9 * size
        indent = following.l > left + 0.8 * size and line.l < following.l - 0.8 * size and ended
        # La primera palabra de la siguiente cabía: la línea acaba ahí a propósito.
        room = right - line.r - 0.3 * size
        short = room > following.first_word() and room > 0.06 * (right - left)
        if starts and (gap or indent or short) or gap and ended:
            out.append(i + 1)
    return out


def _cuts(text: str, lines: list[Line], breaks: list[int]) -> list[int] | None:
    """Posición del texto en la que empieza cada línea de `breaks`."""
    pairs = matched(text, lines)
    if pairs is None:
        return None
    owner = {id(c): k for k, line in enumerate(lines) for c in line.chars}
    out = []
    for k in breaks:
        at = next((i for i, c in pairs if owner[id(c)] >= k), None)
        if at is None or at == 0:
            continue
        while at and text[at - 1] in OPENING:
            at -= 1
        if text[at - 1].isspace():
            out.append(at)
    return sorted(set(out))


def _edge(page_lines: list[Line], own: list[Line]) -> float:
    """Hasta dónde podría llegar el texto de unas líneas: el margen derecho o lo que tengan al lado."""
    bottom, top, right = min(x.b for x in own), max(x.t for x in own), max(x.r for x in own)
    beside = [c.l for x in page_lines if x.b < top and x.t > bottom for c in x.chars if c.l > right + GUTTER]
    return min([max(x.r for x in page_lines), *(x - GUTTER for x in beside)])


def _page(letters: PdfText, page_no: int) -> list[Line]:
    return letters.lines(page_no, (0, 0, 1e5, 1e5))


def join_fragments(doc) -> None:
    """Un párrafo que Docling ha partido a mitad de frase: el segundo trozo sigue justo debajo y en minúscula."""
    from docling_core.types.doc import DocItemLabel, TextItem

    gone, previous = [], None
    for item, _ in list(doc.iterate_items()):
        plain = isinstance(item, TextItem) and item.label in (DocItemLabel.TEXT, DocItemLabel.PARAGRAPH) and len(item.prov) == 1
        if plain and previous is not None and item.text[:1].islower() and not END.search(previous.text) and previous.parent == item.parent:
            page, (l, _, _, t) = _box(item, doc)
            other, (left, bottom, _, _) = _box(previous, doc)
            if page == other and abs(l - left) < 3 and -3 < bottom - t < 9:
                previous.text = previous.orig = f"{previous.text} {item.text}"
                previous.prov[0].bbox = previous.prov[0].bbox.enclosing_bbox([previous.prov[0].bbox, item.prov[0].bbox])
                gone.append(item)
                continue
        previous = item if plain else None
    if gone:
        doc.delete_items(node_items=gone)


def _divide(doc, item, lines: list[tuple[int, Line]], breaks: list[int]) -> None:
    """Parte un bloque en varios, uno por tramo de líneas. `lines`: cada línea con su página."""
    from docling_core.types.doc import BoundingBox, CoordOrigin, ProvenanceItem

    cuts = _cuts(item.text, [x for _, x in lines], breaks) if breaks else None
    if not cuts:
        return
    pieces = [item.text[a:b].strip() for a, b in zip([0, *cuts], [*cuts, len(item.text)], strict=True)]
    spans = list(zip([0, *breaks], [*breaks, len(lines)], strict=True))
    if len(pieces) != len(spans) or not all(pieces):
        return
    previous = item
    for k, (text, (start, end)) in enumerate(zip(pieces, spans, strict=True)):
        # Un recuadro por cada sitio en el que está el párrafo: otra página u otra columna.
        places: list[tuple[int, list[Line]]] = []
        for page_no, line in lines[start:end]:
            if places and places[-1][0] == page_no and line.t <= places[-1][1][-1].t + 2:
                places[-1][1].append(line)
            else:
                places.append((page_no, [line]))
        prov = [ProvenanceItem(page_no=page_no, charspan=(0, len(text)), bbox=BoundingBox(
            l=min(x.l for x in own), b=min(x.b for x in own), r=max(x.r for x in own), t=max(x.t for x in own),
            coord_origin=CoordOrigin.BOTTOMLEFT)) for page_no, own in places]
        if k == 0:
            item.text = item.orig = text
            item.prov = prov
        else:
            previous = doc.insert_text(previous, item.label, text, prov=prov[0])
            previous.prov = prov


def _plain_texts(doc) -> list:
    from docling_core.types.doc import DocItemLabel, TextItem

    return [x for x, _ in doc.iterate_items() if isinstance(x, TextItem) and x.label in (DocItemLabel.TEXT, DocItemLabel.PARAGRAPH) and x.prov]


def _lines_by_box(doc, item, letters: PdfText) -> list[tuple[int, list[Line]]]:
    out = []
    for prov in item.prov:
        box = prov.bbox.to_bottom_left_origin(page_height=doc.pages[prov.page_no].size.height)
        own = letters.lines(prov.page_no, (box.l, box.b, box.r, box.t))
        if own:
            out.append((prov.page_no, own))
    return out


def separate_blocks(doc, letters: PdfText) -> None:
    """Dos bloques de sitios distintos que Docling ha unido (la firma de una carta y su destinatario): la primera palabra
    del segundo cabía donde acaba el primero, así que no es su continuación."""
    for item in _plain_texts(doc):
        lines, breaks = [], []
        for page_no, own in _lines_by_box(doc, item, letters):
            if lines and _starts(own[0]):
                page, last = lines[-1]
                if _edge(_page(letters, page), [last]) - last.r > own[0].first_word() + 0.3 * own[0].size:
                    breaks.append(len(lines))
            lines += [(page_no, x) for x in own]
        _divide(doc, item, lines, breaks)


def split_paragraphs(doc, letters: PdfText) -> None:
    for item in _plain_texts(doc):
        lines, breaks = [], []
        for page_no, own in _lines_by_box(doc, item, letters):
            breaks += [len(lines) + k for k in paragraph_breaks(own, _edge(_page(letters, page_no), own))]
            lines += [(page_no, x) for x in own]
        _divide(doc, item, lines, breaks)


# --- Títulos y números de página -----------------------------------------------------------------------------------


def promote_headings(doc, letters: PdfText) -> None:
    """«1. Introducción» en negrita o más grande que el texto, que Docling da por una lista de un solo punto."""
    from docling_core.types.doc import ListGroup, ListItem

    body = letters.body().size
    lonely = []
    for node, _ in list(doc.iterate_items(with_groups=True)):
        if not isinstance(node, ListGroup) or len(node.children) != 1:
            continue
        item = node.children[0].resolve(doc)
        if not isinstance(item, ListItem) or not item.enumerated or item.children or len(item.text) > 120 or END.search(item.text) or not item.prov:
            continue
        lines = letters.item_lines(item, doc)
        if len(lines) == 1 and (all(c.look.bold for c in lines[0].chars) or lines[0].size > 1.1 * body):
            lonely.append((node, item))
    for node, item in lonely:
        doc.insert_heading(node, f"{item.marker} {item.text}".strip(), level=1, prov=item.prov[0])
    if lonely:
        doc.delete_items(node_items=[node for node, _ in lonely])


def drop_page_numbers(doc) -> None:
    """Un número suelto en el margen es el de la página: pasa a pie, que no se copia al texto."""
    from docling_core.types.doc import ContentLayer, DocItemLabel, TextItem

    found = []
    for item, _ in doc.iterate_items():
        if isinstance(item, TextItem) and re.fullmatch(r"[-–—]?\s*\d{1,4}\s*[-–—]?", item.text.strip()) and len(item.prov) == 1:
            page_no, (_, b, _, t) = _box(item, doc)
            height = doc.pages[page_no].size.height
            if t < 0.09 * height or b > 0.93 * height:
                found.append((item, int(re.search(r"\d+", item.text).group()) - page_no))
    offsets = [offset for _, offset in found]
    for item, offset in found:
        # En su página o a la misma distancia que los demás (un informe que no empieza en la 1).
        if offset == 0 or offsets.count(offset) > 1:
            item.label, item.content_layer = DocItemLabel.PAGE_FOOTER, ContentLayer.FURNITURE


def restore_captions(doc) -> None:
    """«Figura 1. Ocupación mensual» es un pie, no un título."""
    from docling_core.types.doc import DocItemLabel, SectionHeaderItem

    for item in [x for x, _ in doc.iterate_items() if isinstance(x, SectionHeaderItem) and CAPTION.match(x.text)]:
        doc.insert_text(item, DocItemLabel.CAPTION, item.text, prov=item.prov[0] if item.prov else None)
        doc.delete_items(node_items=[item])


def improve(doc, src: Path, words: dict | None = None) -> None:
    """Los arreglos, uno a uno: si uno no puede con un PDF raro, los demás siguen y el documento queda como estaba."""
    from docling_core.types.doc import GroupItem, ListGroup

    def order() -> None:
        reorder(doc, doc.body)
        for group in doc.groups:
            if isinstance(group, GroupItem) and not isinstance(group, ListGroup):
                reorder(doc, group)

    with PdfText(src, words) as letters:
        for step in (lambda: drop_page_numbers(doc), lambda: separate_blocks(doc, letters), order, lambda: join_fragments(doc), lambda: split_paragraphs(doc, letters), lambda: promote_headings(doc, letters),
                     lambda: restore_captions(doc)):
            try:
                step()
            except Exception:  # noqa: BLE001 - es una mejora, nunca un motivo para fallar
                log.warning("documento de Docling sin arreglar", exc_info=True)
