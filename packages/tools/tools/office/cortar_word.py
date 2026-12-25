"""Cortar un DOCX por cualquier sitio y volver a unir lo cortado (dividir-word, D-486).

Una página acaba donde acaba: a mitad de un párrafo, de una fila de una tabla o de una tabla dentro de otra. Cada mitad se queda con el
aspecto que tenía, y si las dos acaban en el mismo archivo (las páginas «1-3, 3-5») vuelven a ser una.
"""
from __future__ import annotations

import copy

from lxml import etree

from tools.office.campos_word import PROPS
from tools.office.paginas_word import CONTENT, SPACE, Pages, breaks_before, on
from tools.office.unir_word import PPR, _sorted, _val, q

MATH = "{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath"
SEEN = (CONTENT - {q("tab"), q("ptab")}) | {q("tbl"), q("altChunk"), q("subDoc"), MATH}
BLOCKS = {q(n) for n in ("p", "tbl", "sdt", "customXml", "altChunk", "subDoc")}
SIDES = ("top", "start", "left", "bottom", "end", "right")
TCPR = ("cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign", "hideMark",
        "headers", "cellIns", "cellDel", "cellMerge", "tcPrChange")
# Lo que se apunta en cada mitad, y se quita al escribirla.
REPEATED = "conversor-repetidas"  # cuántas filas de títulos se han repetido al partir una tabla
REST = "conversor-sigue"  # la segunda parte de un párrafo o de una fila
FILLER = "conversor-relleno"  # el párrafo vacío de una celda que se ha quedado sin nada


def visible(e) -> bool:
    """Si en ese trozo hay algo que se vea."""
    return any(x.tag != q("t") or (x.text or "").strip() for x in e.iter(*SEEN))


def _one(parent, name: str):
    """Ese elemento de unas propiedades, o uno nuevo."""
    if (e := parent.find(q(name))) is None:
        e = etree.Element(q(name))
        parent.insert(0, e) if name == "pPr" else parent.append(e)
    return e


def to_top(p) -> None:
    """Sin espacio delante: arriba de una página no se ve, y al principio de un documento sí."""
    pr = _one(p, "pPr")
    space = _one(pr, "spacing")
    for name in ("beforeLines", "beforeAutospacing"):
        space.attrib.pop(q(name), None)
    space.set(q("before"), "0")
    _sorted(pr, PPR)


def free(body, e):
    """Deja un párrafo o una fila donde se pueda cortar, colgando del cuerpo, y devuelve por dónde. Hay que ir de atrás adelante."""
    while (parent := e.getparent()) is not body:
        first = next((x for x in parent if x.tag in BLOCKS or x.tag == q("tr")), None)
        if e.tag == q("tr"):
            e = cut_table(parent, e)
        elif e is first or parent.tag not in (q("sdtContent"), q("customXml")):
            e = parent
        else:  # un control con varios párrafos se abre para partirlo
            holder = parent.getparent() if parent.tag == q("sdtContent") else parent
            for x in list(parent):
                if x.tag != q("customXmlPr"):
                    holder.addprevious(x)
            holder.getparent().remove(holder)
    return e


def cut_table(table, row):
    """La tabla desde esa fila, con las de títulos repetidas."""
    rows = [x for x in table if x.tag in (q("tr"), q("sdt"), q("customXml"))]
    heads = []
    while len(heads) < len(rows) and on(rows[len(heads)].find(f"{q('trPr')}/{q('tblHeader')}")):
        heads.append(rows[len(heads)])
    at = rows.index(row)
    if at <= len(heads):
        return table
    new = etree.Element(table.tag, attrib=dict(table.attrib))
    new.extend(copy.deepcopy(x) for x in [*table.iterchildren(q("tblPr"), q("tblGrid")), *heads])
    new.set(REPEATED, str(len(heads)))
    for merged in row.iterfind(f"{q('tc')}/{q('tcPr')}/{q('vMerge')}"):  # una celda que venía de más arriba empieza aquí
        merged.set(q("val"), "restart")
    new.extend(rows[at:])
    table.addnext(new)
    return new


def cut_paragraph(doc, p, at):
    """Parte un párrafo por un salto de página, que desaparece. Devuelve lo de detrás, o None si no hay nada."""
    steps, e = [], at
    while e is not p:
        steps.append(e.getparent().index(e))
        e = e.getparent()
    second = copy.deepcopy(p)
    one, two = p, second
    for n in reversed(steps):
        rest, before = one[n + 1:], [x for x in two[:n] if x.tag not in PROPS]
        one, two = one[n], two[n]
        for x in (*rest, *before):
            x.getparent().remove(x)
    for e in (one, two):
        e.getparent().remove(e)
    if not visible(second):
        return None
    if visible(p):
        _follow_on(doc, second)
    if (section := p.find(f"{q('pPr')}/{q('sectPr')}")) is not None:
        section.getparent().remove(section)
    second.set(REST, "1")
    p.addnext(second)
    return second


def _place(e, letter: int):
    """Un sitio por el que cortar delante de esa letra: el propio salto de página, o una marca."""
    if e.tag in (q("br"), q("lastRenderedPageBreak")):
        return e
    at = etree.Element(q("lastRenderedPageBreak"))
    if not letter:
        e.addprevious(at)
        return at
    rest = copy.deepcopy(e)
    e.text, rest.text = e.text[:letter], e.text[letter:]
    for x in (e, rest):
        x.set(SPACE, "preserve")
    e.addnext(at)
    at.addnext(rest)
    return at


def _follow_on(doc, p) -> None:
    """La segunda parte de un párrafo sigue siendo el mismo: ni otro número, ni otra sangría de primera línea, ni otro espacio delante."""
    def of(name: str):
        return _one(_one(p, "pPr"), name)

    margins = {}
    if (at := doc.lists.place(p)) is not None:
        margins = doc.lists.margins(p, *at)
        number = of("numPr")
        for x in list(number):
            number.remove(x)
        etree.SubElement(number, q("numId")).set(q("val"), "0")
    if breaks_before(doc.style, doc.normal, p):
        of("pageBreakBefore").set(q("val"), "0")
    sides = of("ind")
    for name in ("hanging", "hangingChars", "firstLineChars"):
        sides.attrib.pop(q(name), None)
    for name, value in margins.items():
        if sides.get(name) is None:
            sides.set(name, value)
    sides.set(q("firstLine"), "0")
    to_top(p)


def _filled(cell, like) -> None:
    """Una celda acaba siempre en un párrafo."""
    if len(cell) and cell[-1].tag == q("p"):
        return
    p = etree.SubElement(cell, q("p"), {FILLER: "1"})
    if like is not None and (pr := like.find(q("pPr"))) is not None:
        p.append(copy.deepcopy(pr))
        for name in ("numPr", "sectPr"):
            for e in p[0].findall(q(name)):
                p[0].remove(e)


def _under(doc, row) -> bool:
    """Si las celdas de esa tabla dejan margen por debajo; lo normal es que no."""
    table = next(row.iterancestors(q("tbl")))
    of, at, seen = [table.find(q("tblPr"))], _val(table, "tblPr/tblStyle"), set()
    while at in doc.style and at not in seen:
        seen.add(at)
        of.append(doc.style[at].find(q("tblPr")))
        at = _val(doc.style[at], "basedOn")
    said = next((e for pr in of if pr is not None and (e := pr.find(f"{q('tblCellMar')}/{q('bottom')}")) is not None), None)
    return said is not None and said.get(q("w")) not in (None, "0")


def tighten(doc, row) -> None:
    """Sin margen por debajo de lo escrito en una fila con la que se acaba la página: ahí no cabía."""
    under = _under(doc, row)
    for cell in row.iterchildren(q("tc")):
        pr = cell.find(q("tcPr"))
        if pr is not None and (under or pr.find(f"{q('tcMar')}/{q('bottom')}") is not None):
            margins = _one(pr, "tcMar")
            bottom = _one(margins, "bottom")
            bottom.set(q("w"), "0")
            bottom.set(q("type"), "dxa")
            _sorted(margins, SIDES)
            _sorted(pr, TCPR)
        if len(cell) and cell[-1].tag == q("p"):
            space = _one(_one(cell[-1], "pPr"), "spacing")
            for name in ("afterLines", "afterAutospacing"):
                space.attrib.pop(q(name), None)
            space.set(q("after"), "0")
            _sorted(cell[-1][0], PPR)


def _cut_row(doc, row, page: int, pages: Pages):
    """Parte una fila: en cada celda, lo que va desde esa página."""
    cells = row.findall(q("tc"))
    if len(cells) != sum(e.tag in (q("tc"), q("sdt"), q("customXml")) for e in row):
        return None
    tails = []
    for cell in cells:
        blocks = [e for e in cell if e.tag in BLOCKS]
        at = next((n for n, e in enumerate(blocks) if pages.span(e)[1] >= page), len(blocks))
        tail = blocks[at:]
        if tail and pages.span(tail[0])[0] < page:
            rest = divide(doc, tail[0], page, pages)
            tail = [*([rest] if rest is not None else []), *tail[1:]]
        tails.append(tail)
    if not any(visible(e) for tail in tails for e in tail):
        return None
    new = etree.Element(row.tag, {**row.attrib, REST: "1"})
    for e in row.iterchildren(q("tblPrEx"), q("trPr")):
        for height in e.findall(q("trHeight")):
            e.remove(height)
        new.append(copy.deepcopy(e))
    for cell, tail in zip(cells, tails, strict=True):
        like = next((e for e in reversed(cell) if e.tag == q("p")), None)
        other = etree.SubElement(new, q("tc"), dict(cell.attrib))
        other.extend(copy.deepcopy(e) for e in cell.iterchildren(q("tcPr")))
        other.extend(tail)
        for one in (cell, other):
            _filled(one, like)
    tighten(doc, row)
    row.addnext(new)
    return new


def divide(doc, e, page: int, pages: Pages):
    """Separa lo que va desde esa página y lo deja detrás. Devuelve None si no hay por dónde cortar."""
    if e.tag == q("p"):
        turn = next((turn for turn in pages.turns.get(e, []) if turn[0] >= page), None)
        return cut_paragraph(doc, e, _place(*turn[1:])) if turn else None
    if e.tag == q("tr"):
        return _cut_row(doc, e, page, pages)
    if e.tag != q("tbl"):
        return None
    rows = e.findall(q("tr"))
    n = next((n for n, row in enumerate(rows) if pages.span(row)[1] >= page), None)
    if n is None:
        return None
    row = rows[n]
    if pages.span(row)[0] < page:
        row = rest if (rest := _cut_row(doc, row, page, pages)) is not None else next(iter(rows[n + 1:]), None)
    after = cut_table(e, row) if row is not None else e
    return after if after is not e else None


def join(root) -> None:
    """Lo que se ha partido para otro archivo, y que aquí va entero, vuelve a ser uno."""
    for e in list(root.iter(q("tbl"), q("tr"), q("p"))):  # de fuera adentro
        heads, rest = e.attrib.pop(REPEATED, None), e.attrib.pop(REST, None)
        above = e.getprevious()
        if (heads is None and rest is None) or above is None or above.tag != e.tag:
            if heads and int(heads):  # la tabla empieza aquí: lo de delante de su primera fila son los títulos, no su otra mitad
                e.findall(q("tr"))[int(heads)].attrib.pop(REST, None)
            continue
        if e.tag == q("tbl"):
            above.extend(e.findall(q("tr"))[int(heads or 0):])
        elif e.tag == q("tr"):
            for one, two in zip(above.findall(q("tc")), e.findall(q("tc")), strict=False):
                for x, y in zip(one.findall(q("tcPr")), two.findall(q("tcPr")), strict=False):
                    one.replace(x, y)
                one.extend([x for x in two if x.tag != q("tcPr")])
                for x in [x for x in one if FILLER in x.attrib]:
                    one.remove(x)
        else:
            if (section := e.find(f"{q('pPr')}/{q('sectPr')}")) is not None:
                _one(above, "pPr").append(section)
                _sorted(above.find(q("pPr")), PPR)
            above.extend([x for x in e if x.tag != q("pPr")])
        e.getparent().remove(e)
    for e in root.iter(q("p")):
        e.attrib.pop(FILLER, None)
