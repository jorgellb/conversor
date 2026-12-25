"""En qué página va cada trozo de un DOCX (dividir-word, D-486).

Un DOCX no tiene páginas: las hace el programa que lo abre. Word deja escrito dónde las cortó la última vez que lo guardó, y si la
cuenta cuadra con las que dice que tiene, esas son las que ve quien lo ha escrito. Si no, se maqueta con el LibreOffice local, con un
marcador en cada punta de cada párrafo que acaba siendo un destino del PDF, con su página. Por dónde se parte un párrafo que pasa de una
página a otra se sabe por el texto de las dos: con marcadores a mitad de párrafo, LibreOffice corta algunas líneas por otro sitio.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from itertools import accumulate
from pathlib import Path

from lxml import etree

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext
from tools.office.campos_word import codes
from tools.office.hojas import libreoffice
from tools.office.opc import MC, Fragment, parse, written
from tools.office.unir_word import Document, _val, q

TARGET = 'pdf:writer_pdf_Export:{"ExportBookmarksToPDFDestination":{"type":"boolean","value":"true"}}'
MARK = "conversorp"  # solo letras: LibreOffice escribe lo demás en hexadecimal
CONTENT = {q(n) for n in ("t", "drawing", "pict", "object", "tab", "sym", "fldSimple", "footnoteReference", "endnoteReference", "ptab", "noBreakHyphen")}
OFF = ("0", "false", "off")
SPACE = "{http://www.w3.org/XML/1998/namespace}space"
SAME_PAGE = ("continuous", "nextColumn")
PICTURES = (q("drawing"), q("pict"), q("object"))
WORD = re.compile(r"[\u2e80-\u9fff\uac00-\ud7af]|[^\s\u2e80-\u9fff\uac00-\ud7af-]*-+|[^\s\u2e80-\u9fff\uac00-\ud7af-]+")  # y en chino, cada carácter
NEAR = 14  # las letras con las que se reconoce un sitio del texto


def on(e) -> bool:
    return e is not None and e.get(q("val")) not in OFF


def inside(p, *tags: str):
    """Lo de un párrafo, en orden, sin lo que va en sus cuadros de texto ni en la versión para programas antiguos."""
    out = {q("txbxContent"), f"{{{MC}}}Fallback"}
    waiting = [p]
    while waiting:
        e = waiting.pop()
        if e.tag in tags:
            yield e
        waiting += [c for c in reversed(e) if c.tag not in out]


def page_break(e) -> bool:
    return e.tag == q("br") and e.get(q("type")) == "page"


def breaks_before(doc_styles: dict, normal: str | None, p) -> bool:
    """Si el párrafo empieza página, porque lo dice él o su estilo."""
    if (own := p.find(f"{q('pPr')}/{q('pageBreakBefore')}")) is not None:
        return on(own)
    at, seen = _val(p, "pPr/pStyle") or normal, set()
    while at in doc_styles and at not in seen:
        seen.add(at)
        if (own := doc_styles[at].find(f"{q('pPr')}/{q('pageBreakBefore')}")) is not None:
            return on(own)
        at = _val(doc_styles[at], "basedOn")
    return False


def paragraphs(e) -> list:
    return [e] if e.tag == q("p") else list(inside(e, q("p")))


@dataclass
class Pages:
    """Las páginas de cada párrafo, también de los que van en tablas."""
    total: int
    exact: bool  # si son las del propio Word
    start: dict[object, int] = field(default_factory=dict)
    end: dict[object, int] = field(default_factory=dict)
    turns: dict[object, list[tuple[int, object, int]]] = field(default_factory=dict)  # dónde empieza cada página dentro de un párrafo: en qué y por qué letra
    pdf: Path | None = None
    limit: dict[object, int] = field(default_factory=dict)  # la página de lo que va detrás: hasta ahí puede llegar un párrafo
    pictures: dict[object, int] = field(default_factory=dict)
    rows: list = field(default_factory=list)
    tight: set = field(default_factory=set)  # las filas que caben en su página sin el margen de abajo

    def span(self, e) -> tuple[int, int]:
        """La primera y la última página de un párrafo, una fila o una tabla."""
        known = [p for p in paragraphs(e) if p in self.start]
        return (min(self.start[p] for p in known), max(self.end[p] for p in known)) if known else (1, 1)


class _Count:
    """Las páginas según las marcas de Word."""

    def __init__(self, at: _Count | None = None) -> None:
        self.n, self.waiting, self.filled = (at.n, at.waiting, at.filled) if at else (1, False, False)  # `waiting`: ha habido un salto y aún no ha salido nada en la página nueva
        self.turns: list[tuple[int, object, int]] = []

    def turn(self) -> None:
        self.n, self.waiting, self.filled = self.n + 1, False, False

    def settle(self) -> int:
        if self.waiting:
            self.turn()
        self.filled = True
        return self.n

    def paragraph(self, p, before: bool) -> int:
        if before and self.filled:
            self.waiting = True
        start, broken, self.turns = None, None, []
        for e in inside(p, q("br"), q("lastRenderedPageBreak"), *CONTENT):
            if e.tag == q("lastRenderedPageBreak"):
                self.turn()
                if start:
                    self.turns.append((self.n, e, 0))
                continue
            if e.tag == q("br") and not page_break(e):
                continue
            before = self.n
            page = self.settle()
            if start and page > before:
                self.turns.append((page, broken, 0))
            start = start or page
            if page_break(e):
                self.waiting, broken = True, e
        return start or self.settle()


def _by_word(doc: Document, marks: list, styles: dict, normal: str | None) -> Pages | None:
    app = "docProps/app.xml"
    said = re.search(rb"<Pages>\s*(\d+)\s*</Pages>", doc.zf.read(app)) if app in doc.names else None
    if said is None or b"<Application>Microsoft" not in doc.zf.read(app):
        return None
    letters = re.search(rb"<Characters>\s*(\d+)\s*</Characters>", doc.zf.read(app))
    if letters and sum(len("".join((e.text or "").split())) for e in doc.body.iter(q("t"))) > 1.5 * int(letters[1]) + 100:
        return None  # lo ha escrito después otro programa: los que parten de una plantilla de Word siguen diciendo «1 página»
    following = {}  # cómo empieza la sección que viene detrás de cada una
    sections = [e for e in doc.body.iter(q("sectPr")) if e.getparent().tag == q("pPr") or e.getparent() is doc.body]
    for e, after in zip(sections, sections[1:], strict=False):
        following[e] = _val(after, "type") not in SAME_PAGE
    pages = Pages(int(said[1]), True)

    def leads(cell) -> bool:
        return next((x.tag for x in inside(cell, q("br"), q("lastRenderedPageBreak"), *CONTENT)), None) == q("lastRenderedPageBreak")

    def row(e, at: _Count) -> _Count:
        """Lo que hay detrás de una fila. En una que se parte, cada celda lleva sus marcas; si pasa entera, solo la primera."""
        cells = [cell for cell in inside(e, q("tc")) if next(cell.iterancestors(q("tr"))) is e]
        whole, best = bool(cells) and leads(cells[0]), None
        for cell in cells:
            one = _Count(at)
            if whole and not leads(cell):
                one.turn()
            for x in cell:
                if x.tag == q("tbl"):
                    for inner in x.findall(q("tr")):
                        one = row(inner, one)
                else:
                    for p in paragraphs(x):
                        paragraph(p, one, False)
            best = one if best is None or one.n > best.n else best
        return best or at

    def paragraph(p, count: _Count, before: bool) -> None:
        pages.start[p] = count.paragraph(p, before)
        pages.end[p], pages.turns[p] = count.n, count.turns

    count = _Count()
    for e in marks:
        if e.tag == q("p"):
            paragraph(e, count, breaks_before(styles, normal, e))
            if (end := e.find(f"{q('pPr')}/{q('sectPr')}")) is not None and following.get(end):
                count.waiting = True
        elif e.tag == q("tr"):
            count = row(e, count)
    return pages if count.n == pages.total else None


def _mark(n: int) -> list:
    pair = []
    for tag in ("bookmarkStart", "bookmarkEnd"):
        e = etree.Element(q(tag))
        e.set(q("id"), str(1_000_000 + n))
        pair.append(e)
    pair[0].set(q("name"), f"{MARK}{n}")
    return pair


def _as_shown(document: bytes) -> bytes:
    """El «3» de «Figura 3-1» es un campo que LibreOffice cambia por el título del capítulo o por un error, y eso mueve líneas."""
    if b"STYLEREF" not in document:
        return document
    root = parse(document)
    for code in codes(root):
        if code.words[:1] == ["STYLEREF"]:
            code.freeze()
    return written(root)


def _worth(marks: list, rows: list) -> tuple[set, set]:
    """Los párrafos que llevan marcador al principio y al final. Con dos en cada celda, una tabla larga tarda el triple."""
    starts = {e for e in marks if e.tag == q("p")}
    ends = set(starts)
    for row in rows:
        known = paragraphs(row)
        starts.update(known[:1])
        ends.update(known[-1:])
        for cell in inside(row, q("tc")):
            inner = [p for p in cell.iterchildren(q("p"), q("sdt"), q("customXml")) for p in paragraphs(p)]
            if len(inner) > 1 or sum(len(e.text or "") for p in inner for e in inside(p, q("t"))) > NEAR:
                starts.update(inner)
    return starts, ends


def _by_layout(ctx: ToolContext, doc: Document, marks: list) -> Pages:
    import pikepdf

    known = [p for e in marks for p in paragraphs(e)]
    rows = [row for e in marks if e.tag != q("p") for row in inside(e, q("tr"))]
    starts, ends = _worth(marks, rows)
    pictures = [e for p in known for e in inside(p, *PICTURES) if e.getparent().tag == q("r")]
    added = []
    for n, p in enumerate(known):
        at = 1 if len(p) and p[0].tag == q("pPr") else 0
        first, last = _mark(2 * n) if p in starts else [], _mark(2 * n + 1) if p in ends else []
        p[at:at] = first
        p.extend(last)
        added += first + last
    for n, e in enumerate(pictures, 2 * len(known)):
        for mark in _mark(n):
            e.getparent().addprevious(mark)
            added.append(mark)
    marked = Fragment(doc)
    marked.changed[doc.main] = _as_shown(written(doc.document))
    path = ctx.work / "paginas.docx"
    marked.save(path)
    for e in added:
        e.getparent().remove(e)
    pdf, found = libreoffice(ctx, path, TARGET), {}
    with pikepdf.open(pdf) as laid:
        numbers = {page.objgen: n for n, page in enumerate(laid.pages, 1)}
        for key, to in (laid.Root.get("/Dests") or {}).items():
            if key.startswith(f"/{MARK}") and key[len(MARK) + 1:].isdigit():
                to = to.D if isinstance(to, pikepdf.Dictionary) else to
                found[int(key[len(MARK) + 1:])] = numbers.get(to[0].objgen, 1)
    if not found:
        raise ToolError(ErrorCode.ENGINE_FAILED, "LibreOffice no ha dicho en qué página va cada párrafo")
    pages, number = Pages(len(numbers), False, pdf=pdf), {p: n for n, p in enumerate(known)}
    pages.pictures = {e: found[n] for n, e in enumerate(pictures, 2 * len(known)) if n in found}

    pages.rows = rows

    def walk(e, now: int) -> int:
        """Lo que no se ve (un párrafo oculto) no tiene sitio: va con lo de antes."""
        if e.tag == q("p"):
            pages.start[e] = now = max(now, found.get(2 * number[e], now))
            pages.end[e] = now = max(now, found.get(2 * number[e] + 1, now))
        elif e.tag == q("tr"):
            if (first := next(iter(paragraphs(e)), None)) is not None:
                now = max(now, found.get(2 * number[first], now))
            return max((walk(cell, now) for cell in e), default=now)  # las celdas van una al lado de otra
        else:
            for x in e:
                now = walk(x, now)
        return now

    def bound(e, after: int) -> int:
        if e.tag == q("p"):
            pages.limit[e] = after
            return pages.start[e]
        if e.tag == q("tr"):
            return min((bound(cell, after) for cell in e), default=after)
        for x in reversed(e):
            after = bound(x, after)
        return after

    now = 1
    for e in marks:
        now = walk(e, now)
    after = pages.total
    for e in reversed(marks):
        after = bound(e, after)
    return pages


def _plain(text: str) -> str:
    """Solo las letras y las cifras: lo que se reconoce igual en el documento y en el PDF."""
    return "".join(c for c in unicodedata.normalize("NFKD", text).casefold() if c.isalnum())


def _turn(p, pages: Pages, before: str, after: str, page: int) -> tuple[object, int] | None:
    """Lo primero de un párrafo que va en esa página, sabiendo el texto de la de antes y el de ella."""
    words, text, broken = [], "", False  # en qué elemento, por qué letra, y de dónde a dónde va en el texto
    for e in inside(p, q("t"), q("br"), *PICTURES):
        if e.tag == q("t"):
            for m in WORD.finditer(e.text or ""):
                if said := _plain(m[0]):
                    words.append((e, m.start(), len(text), len(text) + len(said)))
                    text += said
                    broken = False
        elif e.tag != q("br"):
            words.append((e, 0, len(text), len(text)))
        broken = broken or page_break(e)
    if not words:
        return None
    if not any(e in pages.pictures for e, *_ in words):
        if text in before:
            return None
        cut = next(k for k in range(len(words) - 1, -1, -1) if text[:words[k][2]] in before)
        if text[words[cut][2]:] in after:  # lo de antes está entero en una página y lo de después en la otra
            return words[cut][:2]

    def side(e, a: int, b: int) -> int:
        """1 si está en la página de antes, -1 si está en esta y 0 si no se sabe."""
        if e in pages.pictures:
            return 5 if pages.pictures[e] < page else -5
        near = text[a:a + NEAR], text[max(b - NEAR, 0):b]
        return int(any(x in before and x not in after for x in near)) - int(any(x in after and x not in before for x in near))

    score = list(accumulate((side(e, a, b) for e, _, a, b in words), initial=0))
    if page <= pages.end[p] and not broken:
        score.pop()  # si el párrafo llega a esa página es que algo tiene en ella
    best = max(score)
    ties = [n for n, x in enumerate(score) if x == best]
    # Una frase que sale en las dos páginas no dice en cuál está: vale lo que va más arriba en la nueva.
    tops = {n: top for n in ties if n < len(words) and (top := after.find(text[words[n][2]:][:NEAR] or "·")) >= 0}
    at = min(tops, key=tops.__getitem__) if len(ties) > 1 and tops and (page <= pages.end[p] or ties[-1] < len(words)) else ties[-1]
    return words[at][:2] if at < len(words) else None


def _settle_rows(pages: Pages, wanted: list[int], text_of: Callable[[int], str]) -> None:
    """En qué página están las filas de celdas cortas: un «5» sale en todas, pero la fila entera solo en una."""
    def put(p, page: int, there: bool) -> None:
        best = max if there else min
        pages.start[p], pages.end[p], pages.limit[p] = (best(x[p], page) for x in (pages.start, pages.end, pages.limit))

    for row in pages.rows:
        known = paragraphs(row)
        said = [_plain("".join(e.text or "" for e in inside(p, q("t")))) for p in known]
        whole = "".join(said)
        low, high = min((pages.start[p] for p in known), default=0), max((max(pages.limit[p], pages.end[p]) for p in known), default=0)
        for page in sorted(n for n in wanted if low < n <= high) if whole else ():
            before, after = text_of(page - 1), text_of(page)
            if (whole in before) != (whole in after) and min(pages.start[p] for p in known) == page - 1:
                if whole in before and max(pages.end[p] for p in known) >= page:
                    pages.tight.add(row)
                for p in known:
                    put(p, page if whole in after else page - 1, whole in after)
                continue
            for n, (p, text) in enumerate(zip(known, said, strict=True)):
                if text and len(text) <= NEAR and pages.start[p] in (page - 1, page) and max(pages.limit[p], pages.end[p]) >= page and whole not in before:
                    near = "".join(said[:n])[-NEAR:] + text, text + "".join(said[n + 1:])[:NEAR]
                    here, there = any(x in before for x in near), any(x in after for x in near)
                    if here != there:
                        put(p, page if there else page - 1, there)


def find_turns(pages: Pages, wanted: list[int]) -> None:
    """Busca por dónde empiezan esas páginas dentro de los párrafos que pasan de una a otra."""
    import pypdfium2

    if pages.exact:  # Word ya lo ha dicho
        return
    pdf = pypdfium2.PdfDocument(pages.pdf)
    text_of = cache(lambda n: _plain(pdf[n - 1].get_textpage().get_text_range()))
    try:
        _settle_rows(pages, wanted, text_of)
        for p, limit in pages.limit.items():
            for page in sorted(n for n in wanted if pages.start[p] < n <= max(limit, pages.end[p])):
                if (at := _turn(p, pages, text_of(page - 1), text_of(page), page)) is None:
                    continue
                pages.end[p] = max(pages.end[p], page)
                if at == next(((e, 0) for e in inside(p, *CONTENT)), None):
                    pages.start[p] = page  # todo lo suyo está ahí
                else:
                    pages.turns.setdefault(p, []).append((page, *at))
    finally:
        pdf.close()


def pages_of(ctx: ToolContext, doc: Document, marks: list, styles: dict, normal: str | None) -> Pages:
    """En qué páginas está cada párrafo o fila."""
    return _by_word(doc, marks, styles, normal) or _by_layout(ctx, doc, marks)
