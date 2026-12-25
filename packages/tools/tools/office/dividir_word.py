"""dividir-word (D-486): un documento en varios, por páginas, por capítulos, por saltos o por secciones.

Cada archivo es el documento sin lo demás: sus estilos, sus encabezados y sus márgenes, y solo las imágenes, las notas y los
comentarios de su texto. Lo que se rompería al separarlo se arregla: los capítulos y las listas siguen con su número
(`listas_word.py`), «Figura 5» sigue siendo la 5 y una referencia a algo que está en otro archivo se queda como texto, en vez del
«¡Error! No se encuentra el origen de la referencia» que pondría Word.
"""
from __future__ import annotations

import copy
import re
import zipfile
from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext
from tools.office.antiguos import modern
from tools.office.campos_word import Code, codes, drop, open_up
from tools.office.cortar_word import BLOCKS, SEEN, cut_paragraph, divide, free, join, tighten, to_top, visible
from tools.office.listas_word import Lists, State
from tools.office.opc import MC, Fragment, R, Rel, parse, written
from tools.office.paginas_word import SAME_PAGE, breaks_before, find_turns, inside, on, page_break, pages_of
from tools.office.unir_word import KINDS, MAX_XML, NOTES, W14, Document, Merger, _default, _val, q, rel
from tools.reparto import Share, handed_over, ranges

CUT = "conversor-corte"
WHOLE = {"styles", "numbering", "settings", "webSettings", "fontTable", "theme"}  # lo del documento entero que hace falta en todos
COUNTS = r"<(HeadingPairs|TitlesOfParts|Pages|Words|Characters|CharactersWithSpaces|Lines|Paragraphs|HLinks|DigSig)>.*?</\1>"
# Las propiedades del propio archivo, a las que puede estar atado un control (el título de la portada). Los demás datos no van.
OWN_DATA = {"{6C3C8BC8-F283-45AE-878A-BAB7291924A1}", "{6668398D-A668-4E3E-A5EB-62B293D839F1}"}
PAIRS = [("bookmarkStart", "bookmarkEnd"), ("commentRangeStart", "commentRangeEnd"), ("permStart", "permEnd"), ("moveFromRangeStart", "moveFromRangeEnd"),
         ("moveToRangeStart", "moveToRangeEnd"), *((f"customXml{n}RangeStart", f"customXml{n}RangeEnd") for n in ("Ins", "Del", "MoveFrom", "MoveTo"))]
OPENING = {q(a) for a, _ in PAIRS}
FALLBACK = f"{{{MC}}}Fallback"

SAID = {
    "es": {"titulos": "{files} partes, una por cada título.", "paginas": "{n} páginas en {files} archivos.", "saltos": "{files} archivos, uno por cada salto de página.",
           "secciones": "{files} secciones, cada una en su archivo.", "one": "Todo el documento va en un archivo: no había nada que dividir.",
           "rangos": "Páginas elegidas del documento, que tiene {n}.",
           "layout": "El documento no guarda dónde empieza cada página: se ha calculado al maquetarlo y puede variar un poco respecto a Word.",
           "links": "{n} enlace(s) o referencia(s) a partes que están en otro archivo se han quedado como texto."},
    "en": {"titulos": "{files} parts, one for each heading.", "paginas": "{n} pages in {files} files.", "saltos": "{files} files, one for each page break.",
           "secciones": "{files} sections, each in its own file.", "one": "The whole document goes in one file: there was nothing to split.",
           "rangos": "Pages chosen from the document, which has {n}.",
           "layout": "The document does not say where each page starts: it was worked out by laying it out and may differ slightly from Word.",
           "links": "{n} link(s) or reference(s) to parts that are in another file have been left as text."},
}
FRONT = {"es": "inicio", "en": "beginning"}


def said(p) -> str:
    """El texto de un párrafo."""
    return " ".join("".join(x.text or "" if x.tag == q("t") else " " for x in inside(p, q("t"), q("tab"), q("br"))).split())


def counted(root) -> Iterator:
    """Los párrafos de un trozo, sin repetir los que van también en la versión para programas antiguos."""
    return (p for p in root.iter(q("p")) if next(p.iterancestors(FALLBACK), None) is None)


class Text(Document):
    """El documento que se divide."""

    def opened(self) -> None:
        super().opened()
        root = self.root("styles")
        self.style = {s.get(q("styleId"), ""): s for s in root.iter(q("style"))} if root is not None else {}
        self.called = {i: (_val(s, "name") or "").lower() for i, s in self.style.items()}
        self.normal = _default(self.style, "paragraph")
        self.lists = Lists(self.root("numbering"), self.style, self.normal)
        self.levels: dict[str | None, int | None] = {}
        settings = self.root("settings")
        self.even_odd = settings is not None and on(settings.find(q("evenAndOddHeaders")))
        if self.body.find(q("sectPr")) is None:
            etree.SubElement(self.body, q("sectPr"))

    def heading(self, p) -> int | None:
        """El nivel de un título, de 0 a 8; None si no lo es."""
        if p.tag != q("p"):
            return None
        own = _val(p, "pPr/outlineLvl") or ""
        level = int(own) if own.isdigit() else self._level(_val(p, "pPr/pStyle") or self.normal)
        return level if level is not None and level < 9 and said(p) else None

    def _level(self, i: str | None) -> int | None:
        if i not in self.levels:
            found, at, seen = None, i, set()
            while found is None and at in self.style and at not in seen:
                seen.add(at)
                value, name = _val(self.style[at], "pPr/outlineLvl") or "", re.fullmatch(r"heading ([1-9])", self.called[at])
                found = int(value) if value.isdigit() else int(name[1]) - 1 if name else None
                at = _val(self.style[at], "basedOn")
            self.levels[i] = found
        return self.levels[i]

    def blocks(self) -> list:
        """Los párrafos y las tablas del cuerpo, también los que van dentro de un control de contenido."""
        found, waiting = [], list(reversed(self.body))
        while waiting:
            e = waiting.pop()
            if e.tag in (q("p"), q("tbl"), q("altChunk"), q("subDoc")):
                found.append(e)
            elif e.tag in (q("sdt"), q("sdtContent"), q("customXml")):
                waiting += reversed(e)
        return found

    def sections(self) -> list:
        return [e for e in self.body.iter(q("sectPr")) if e.getparent().tag == q("pPr") or e.getparent() is self.body]


# --- Cortar -----------------------------------------------------------------------------------------------------------


@dataclass
class Part:
    """Lo que va en un archivo: del bloque `start` al `end`, sin él (None: hasta el final)."""
    label: str
    start: object
    end: object | None


def _parts(doc: Text, marks: list, groups: list[tuple[str, int, int]]) -> list[Part]:
    """Corta el cuerpo para esos grupos de párrafos y filas."""
    wanted = sorted({n for _, a, b in groups for n in (a, b) if n < len(marks)}, reverse=True)
    place = {n: free(doc.body, marks[n]) for n in wanted}
    return [Part(label, place[a], place.get(b)) for label, a, b in groups]


def _numbered(groups: list[tuple[int, int]], names: list[str] | None = None, first: int = 1) -> list[tuple[str, int, int]]:
    wide = len(str(len(groups) - 1 + first))
    return [(f"{str(n).zfill(wide)}{f' {names[k]}' if names else ''}", a, b) for k, (n, (a, b)) in enumerate(zip(range(first, first + len(groups)), groups, strict=True))]


def _nothing(detail: str) -> ToolError:
    return ToolError(ErrorCode.INVALID_OPTIONS, detail)


def _by_headings(doc: Text, options, locale: str) -> list[Part]:
    marks = doc.blocks()
    levels = {n: level for n, e in enumerate(marks) if (level := doc.heading(e)) is not None}
    if not levels:
        raise _nothing("split_no_headings")
    # Un título solo en su nivel es el del documento, no un capítulo.
    several = [v for v in range(9) if sum(x == v for x in levels.values()) > 1]
    top = (several[0] if several else min(levels.values())) + int(options.nivel) - 1
    starts = [n for n, level in levels.items() if level <= top]
    groups: list[tuple[int, int]] = []
    for a, b in zip(starts, [*starts[1:], len(marks)], strict=True):
        if groups and all(n in levels or not visible(marks[n]) for n in range(*groups[-1])) and levels[a] > levels[groups[-1][0]]:
            groups[-1] = (groups[-1][0], b)  # un título seguido de otro de dentro: van juntos
        else:
            groups.append((a, b))
    names, front = [said(marks[a]) for a, _ in groups], any(visible(e) for e in marks[:starts[0]])
    if front:  # la portada y el índice
        groups, names = [(0, starts[0]), *groups], [FRONT.get(locale, FRONT["es"]), *names]
    if len(groups) < 2:
        raise _nothing("split_few_headings")
    return _parts(doc, marks, _numbered(groups, names, 0 if front else 1))


def _by_sections(doc: Text) -> list[Part]:
    marks, kinds = doc.blocks(), [_val(e, "type") for e in doc.sections()]
    ends = [n for n, e in enumerate(marks) if e.tag == q("p") and e.find(f"{q('pPr')}/{q('sectPr')}") is not None]
    starts = [n + 1 for n, kind in zip(ends, kinds[1:], strict=False) if kind not in SAME_PAGE] or [n + 1 for n in ends]
    starts = [0, *(n for n in starts if n < len(marks))]
    groups = [(a, b) for a, b in zip(starts, [*starts[1:], len(marks)], strict=True) if any(visible(e) for e in marks[a:b])]
    if len(groups) < 2:
        raise _nothing("split_one_section")
    return _parts(doc, marks, _numbered(groups))


def _by_breaks(doc: Text) -> list[Part]:
    marks, sections = doc.blocks(), doc.sections()
    turns = {e: _val(after, "type") not in SAME_PAGE for e, after in zip(sections, sections[1:], strict=False)}
    cuts: list = []
    following = None

    def cut(e) -> None:
        place = free(doc.body, e) if e is not None else None
        if place is not None and (not cuts or cuts[-1] is not place):
            cuts.append(place)

    for n, p in reversed(list(enumerate(marks))):  # de atrás adelante: lo de delante aún está como estaba
        if p.tag == q("p"):
            section = p.find(f"{q('pPr')}/{q('sectPr')}")
            if section is not None and turns.get(section):
                cut(following)
            breaks = [e for e in inside(p, q("br")) if page_break(e)]
            for e in reversed(breaks):
                following = second if (second := cut_paragraph(doc, p, e)) is not None else following
                cut(following)
            if breaks and not visible(p) and p.find(f"{q('pPr')}/{q('sectPr')}") is None:
                p.getparent().remove(p)  # solo llevaba el salto
                continue
            if n and breaks_before(doc.style, doc.normal, p):
                cut(p)
        following = p
    return _between(doc, cuts[::-1], "split_no_breaks")


def _between(doc: Text, cuts: list, detail: str) -> list[Part]:
    """Lo que hay entre cada corte y el siguiente, sin los trozos en blanco."""
    blocks = [e for e in doc.body if e.tag != q("sectPr")]
    starts = sorted({0, *(blocks.index(e) for e in cuts)})
    groups = [(a, b) for a, b in zip(starts, [*starts[1:], len(blocks)], strict=True) if any(visible(e) for e in blocks[a:b])]
    if len(groups) < 2:
        raise _nothing(detail)
    return [Part(label, blocks[a], blocks[b] if b < len(blocks) else None) for label, a, b in _numbered(groups)]


def _new_page(doc: Text, marks: list, n: int) -> bool:
    """Si ese párrafo empieza página porque alguien lo ha dicho, y no porque se haya acabado la de antes."""
    before = marks[n - 1]
    return breaks_before(doc.style, doc.normal, marks[n]) or before.tag == q("p") and (
        before.find(f"{q('pPr')}/{q('sectPr')}") is not None or bool(_edge(reversed(list(inside(before, q("br"), *SEEN))))))


def _by_pages(ctx: ToolContext, doc: Text) -> tuple[list[Part], int, bool]:
    marks = []
    for e in doc.blocks():
        marks += e.findall(q("tr")) or [e] if e.tag == q("tbl") else [e]
    if not marks:
        raise ToolError(ErrorCode.CORRUPT_FILE, "split_no_text")
    pages, options = pages_of(ctx, doc, marks, doc.style, doc.normal), ctx.options
    total = pages.total
    if total < 2:
        raise _nothing("split_one_page")
    if options.modo == "rangos":
        chosen = []
        for label, places in ranges(options.rangos, total):
            if any(k - 1 not in places for k in places[1:]):  # «impares» o «pares»: sueltas no forman un documento
                raise ToolError(ErrorCode.INVALID_OPTIONS, f"range_invalid:{label[:30]}")
            chosen.append((label, places[0] + 1, places[-1] + 1))
    else:
        chosen = [(str(n).zfill(len(str(total))), n, min(n + options.paginas - 1, total)) for n in range(1, total + 1, options.paginas)]

    # Lo que pasa de un archivo a otro se corta donde cambia la página.
    wanted = sorted({n for _, a, b in chosen for n in (a, b + 1) if 1 < n <= total}, reverse=True)
    find_turns(pages, wanted)
    first, last = ([pages.span(e)[side] for e in marks] for side in (0, 1))
    for page in wanted:
        n = bisect_left(first, page) - 1
        if n >= 0 and last[n] >= page and (rest := divide(doc, marks[n], page, pages)) is not None:
            marks.insert(n + 1, rest)
            first.insert(n + 1, page)
            last.insert(n + 1, last[n])
            last[n] = page - 1
            continue
        if n >= 0 and marks[n].tag == q("tr") and (marks[n] in pages.tight or last[n] >= page):
            tighten(doc, marks[n])
        if n + 1 < len(marks) and marks[n + 1].tag == q("p") and first[n + 1] == page and not _new_page(doc, marks, n + 1):
            to_top(marks[n + 1])

    groups = []
    for label, a, b in chosen:
        start, end = bisect_left(first, a), bisect_left(first, b + 1)
        seen = [n for n in range(start, end) if marks[n].tag != q("p") or visible(marks[n])]
        if seen:  # los párrafos vacíos de las puntas serían una hoja en blanco
            start = seen[0] if seen[0] > start and _new_page(doc, marks, seen[0]) else start
            end = seen[-1] + 1 if b < total and not any(e.find(f"{q('pPr')}/{q('sectPr')}") is not None for e in marks[seen[-1] + 1:end]) else end
        if options.modo == "rangos":
            groups.append((label, start if start < end else max(start - 1, 0), max(end, 1)))  # una página que llena una fila que viene de antes
        elif any(visible(e) for e in marks[start:end]):
            groups.append((label, start, end))
    if options.modo == "paginas" and options.paginas > 1:
        groups = _numbered([(a, b) for _, a, b in groups])
    return _parts(doc, marks, groups), total, pages.exact


# --- Lo que se queda sin su otra mitad --------------------------------------------------------------------------------


def _pairs(body) -> None:
    """Marcadores y tramos comentados que empiezan en un archivo y acaban en otro."""
    paragraphs = list(body.iter(q("p")))
    for first, last in PAIRS:
        starts = {e.get(q("id")): e for e in body.iter(q(first))}
        ends = {e.get(q("id")): e for e in body.iter(q(last))}
        for i in ends.keys() - starts.keys():
            ends[i].getparent().remove(ends[i])
        for i in starts.keys() - ends.keys():
            if first == "bookmarkStart" and paragraphs:
                end = etree.SubElement(paragraphs[-1], q(last))
                end.set(q("id"), i)
            else:
                starts[i].getparent().remove(starts[i])


# --- Cada archivo -----------------------------------------------------------------------------------------------------


@dataclass
class Before:
    """Cómo estaba el documento donde empieza un archivo."""
    section: int
    whole: bool  # si empieza ahí la sección
    lists: State
    titles: dict[str, str]  # el último párrafo de cada estilo que nombran los encabezados


class Splitter:
    """El documento ya cortado: el texto de cada trozo y lo que hay que saber de lo que iba antes."""

    def __init__(self, doc: Text, parts: list[Part]):
        self.doc, self.parts = doc, parts
        body = doc.body
        self.notes = {kind: found for kind in NOTES if (found := doc.part(kind))}
        self.sections = [copy.deepcopy(e) for e in doc.sections()]
        self.heads = self._heads()
        self.titled = self._titled()
        body.remove(body.find(q("sectPr")))
        self._places()
        self.before: dict[object, Before] = {}
        self.last: dict[object | None, int] = {}  # la sección de lo último que va antes de cada corte
        self._walk()
        cuts = {e for part in parts for e in (part.start, part.end) if e is not None}
        self.order: dict[object | None, int] = {}
        for e in [x for x in body if x in cuts]:
            self.order[e] = len(self.order) + 1
            e.addprevious(etree.PI(CUT))
        self.order[None] = len(self.order) + 1
        body.insert(0, etree.PI(CUT))  # lo de delante del primer corte también es un trozo, que puede no ir en ningún archivo
        body.append(etree.PI(CUT))
        self.head, *self.texts, self.tail = written(doc.document).split(etree.tostring(etree.PI(CUT)))

    def _places(self) -> None:
        """Un marcador que se abre justo delante de un corte es de lo que viene detrás."""
        moved = {}
        for part in self.parts:
            for name in ("start", "end"):
                e = at = getattr(part, name)
                while at is not None and (previous := at.getprevious()) is not None and previous.tag in OPENING:
                    at = previous
                if at is not e:
                    moved[e] = at
        for part in self.parts:
            part.start, part.end = moved.get(part.start, part.start), moved.get(part.end, part.end)

    def _heads(self) -> list[dict[tuple[str, str], str]]:
        """Los encabezados y pies de cada sección: la que no dice los suyos lleva los de la anterior."""
        found, now = [], {}
        for section in self.sections:
            for part, when in KINDS:
                for e in section.findall(q(f"{part}Reference")):
                    if (e.get(q("type")) or "default") == when:
                        now = {**now, (part, when): e.get(rel("id"), "")}
            found.append(now)
        return found

    def _titled(self) -> set[str]:
        """Los estilos que copia algún encabezado («Capítulo 3» arriba de cada página)."""
        doc, found = self.doc, set()
        for r in doc.rels.values():
            if r.kind in ("header", "footer") and r.target in doc.names and b"STYLEREF" in (data := doc.zf.read(r.target)):
                for code in codes(parse(data)):
                    if code.words[:1] == ["STYLEREF"] and len(code.words) > 1:
                        found |= self.styles_called(code.words[1])
        return found

    def styles_called(self, name: str) -> set[str]:
        """Los estilos que se llaman así. En un Word en español «Título 1» es, dentro del archivo, «heading 1»."""
        called = self.doc.called
        if same := {i for i, x in called.items() if x == name.lower()}:
            return same
        number = re.fullmatch(r"(?:\D+ )?([1-9])", name)
        return {i for i, x in called.items() if number and x == f"heading {number[1]}"}

    def _walk(self) -> None:
        doc, section, last, fresh, titles = self.doc, 0, 0, True, {}
        starts, ends = {part.start for part in self.parts}, {part.end for part in self.parts}
        for e in doc.body:
            if e in ends:
                self.last[e] = last
            if e in starts:
                self.before[e] = Before(section, fresh, doc.lists.state(), dict(titles))
            last = section
            for p in counted(e):
                doc.lists.count(p)
                if self.titled and (_val(p, "pPr/pStyle") or doc.normal) in self.titled and (text := said(p)):
                    titles[_val(p, "pPr/pStyle") or doc.normal] = text
            if e.tag in BLOCKS:
                closed = sum(x.getparent().tag == q("pPr") for x in e.iter(q("sectPr")))
                section, fresh = section + closed, closed > 0
        self.last[None] = last

    def piece(self, part: Part) -> Piece:
        a, b = self.order[part.start], self.order[part.end]
        root = parse(b"".join([self.head, *self.texts[a:b], self.tail]))
        return Piece(self, root, self.before[part.start], self.last[part.end])


def _edge(nodes) -> list:
    """Los saltos de página que hay antes de lo primero que se ve."""
    found = []
    for e in nodes:
        if page_break(e):
            found.append(e)
        elif e.tag in SEEN and visible(e):
            break
    return found


def _rids(root) -> set[str]:
    """Las relaciones que usa un texto: sus imágenes, sus enlaces, sus gráficos."""
    return {v for e in root.iter(etree.Element) for k, v in e.attrib.items() if k.startswith(f"{{{R}}}") or k.rsplit("}", 1)[-1] == "relid"}


class Piece(Fragment):
    """Un documento con un trozo del texto."""

    def __init__(self, whole: Splitter, root, before: Before, last: int):
        super().__init__(whole.doc)
        self.whole, self.before, self.root, self.body = whole, before, root, root.find(q("body"))
        self.kinds = set(WHOLE)  # lo que cuelga del documento y va entero
        self.used: dict[str, set[str]] = {}  # de lo demás, las relaciones que se usan
        self.links: set[str] = set()
        self.numbered: set[tuple[str, bool]] = set()
        self.cited = self.variables = False
        join(self.body)
        self._trim()
        self._sections(last)
        self._lists()
        _pairs(self.body)
        self.notes = self._notes()
        self.names = {(e.get(q("name")) or "").lower() for story in (self.body, *self.notes.values()) for e in story.iter(q("bookmarkStart"))}
        self.styles = {e.get(q("val")) for e in self.body.iter(q("pStyle"), q("rStyle"))}
        for story in (self.body, *self.notes.values()):
            self._settle(story, story is self.body)
        self._attached()

    # --- El texto ---

    @staticmethod
    def _closes(p) -> bool:
        return p.find(f"{q('pPr')}/{q('sectPr')}") is not None

    def _trim(self) -> None:
        """Sin los saltos de página que han quedado en las puntas: serían una hoja en blanco."""
        blocks = [e for e in self.body if e.tag in BLOCKS]
        while blocks and blocks[0].tag == q("p") and (breaks := _edge(inside(blocks[0], q("br"), *SEEN))):
            for e in breaks:
                drop(e)
            if visible(blocks[0]) or self._closes(blocks[0]):
                break
            self.body.remove(blocks.pop(0))
        blank = 0  # los párrafos vacíos del final
        while blank < len(blocks) and blocks[-1 - blank].tag == q("p") and not visible(blocks[-1 - blank]) and not self._closes(blocks[-1 - blank]):
            blank += 1
        end = len(blocks) - blank
        broken = next((n for n in range(end, len(blocks)) if any(page_break(e) for e in blocks[n].iter(q("br")))), None)
        if end and blocks[end - 1].tag == q("p") and (breaks := _edge(reversed(list(inside(blocks[end - 1], q("br"), *SEEN))))):
            for e in breaks:
                drop(e)
            broken = end
        for e in blocks[broken:] if broken is not None else ():
            self.body.remove(e)

    def _sections(self, last: int) -> None:
        """La última sección va al final del cuerpo, y cada una dice sus encabezados: la que los tomaba de otra ya no la tiene delante."""
        whole, body = self.whole, self.body
        blocks = [e for e in body if e.tag in BLOCKS]
        final = blocks[-1].find(f"{q('pPr')}/{q('sectPr')}") if blocks and blocks[-1].tag == q("p") else None
        if final is None:
            final = copy.deepcopy(whole.sections[last])
        else:
            final.getparent().remove(final)
            if not visible(blocks[-1]) and len(blocks) > 1 and blocks[-2].tag == q("p"):
                body.remove(blocks.pop())  # solo llevaba el final de la sección
        if not blocks or blocks[-1].tag != q("p"):
            body.append(close := Merger._tiny())  # Word pide un párrafo detrás de una tabla
            close.find(f".//{q('rPr')}").insert(0, etree.Element(q("vanish")))
            margins = final.find(q("pgMar"))  # si la tabla llena la hoja, ese párrafo no cabe y sale otra en blanco: el margen le cede su punto
            if margins is not None and (bottom := margins.get(q("bottom"), "")).isdigit() and int(bottom) > 20:
                margins.set(q("bottom"), str(int(bottom) - 20))
        sections = [*(e for e in body.iter(q("sectPr")) if e.getparent().tag == q("pPr")), final]
        body.append(final)
        for e in sections[0].findall(q("type")):
            sections[0].remove(e)
        if not self.before.whole:  # empieza a mitad de una sección: ni es su primera página ni la que lleva su número
            for e in sections[0].findall(q("titlePg")):
                sections[0].remove(e)
            for e in sections[0].findall(q("pgNumType")):
                e.attrib.pop(q("start"), None)
        for n, section in enumerate(sections, self.before.section):
            heads = whole.heads[min(n, len(whole.heads) - 1)]
            for e in section.findall(q("headerReference")) + section.findall(q("footerReference")):
                section.remove(e)
            shown = {"default", *(["first"] if on(section.find(q("titlePg"))) else []), *(["even"] if self.base.even_odd else [])}
            for (part, when), rid in reversed(heads.items()):
                if when in shown:
                    e = etree.Element(q(f"{part}Reference"))
                    e.set(q("type"), when)
                    e.set(rel("id"), rid)
                    section.insert(0, e)

    def _lists(self) -> None:
        part = next((r.target for r in self.base.rels.values() if r.kind == "numbering"), None)
        if (root := self.base.lists.carry_on(self.before.lists, list(counted(self.body)))) is not None:
            self.changed[part] = written(root)

    def _notes(self) -> dict[str, object]:
        """Las notas y los comentarios de este texto, cada parte por su nombre. Las rayas que separan las notas van siempre."""
        found: dict[str, object] = {}
        for kind, tag in NOTES.items():
            if (part := self.whole.notes.get(kind)) is None:
                continue
            ids = {e.get(q("id")) for story in (self.body, *found.values()) for e in story.iter(q(f"{tag}Reference"))}
            if not ids and kind == "comments":
                continue
            name, source = part
            root = etree.Element(source.tag, attrib=dict(source.attrib), nsmap=source.nsmap)
            root.extend(copy.deepcopy(e) for e in source.iterchildren(q(tag)) if e.get(q("type")) not in (None, "normal") or e.get(q("id")) in ids)
            found[name] = root
            self.kinds.add(kind)
        return found

    def _settle(self, root, text: bool = False) -> None:
        """Los campos y enlaces de un texto que ya no pueden ser lo que eran."""
        for code in codes(root):
            words = code.words
            what, target = words[0].upper() if words else "", words[1] if len(words) > 1 else ""
            self.cited |= what in ("CITATION", "BIBLIOGRAPHY")
            self.variables |= what == "DOCVARIABLE"
            if code.nested or not target:
                continue
            if what == "HYPERLINK" and target == "\\l" and len(words) > 2:
                target = words[2]
            elif what not in ("REF", "PAGEREF", "NOTEREF"):
                if what == "STYLEREF":
                    self._title(code)
                elif what == "SEQ" and text:
                    self._follow(code)
                continue
            if self._gone(target):
                code.freeze()
        for e in list(root.iter(q("hyperlink"))):
            if e.get(q("anchor")) and not e.get(rel("id")) and self._gone(e.get(q("anchor"))):
                open_up(e)
        for e in [e for e in root.iter(etree.Element) if e.tag.endswith("}dataBinding")]:
            if next((v.upper() for k, v in e.attrib.items() if k.endswith("}storeItemID")), "") not in OWN_DATA:
                e.getparent().remove(e)

    def _gone(self, name: str) -> bool:
        gone = name.lower() not in self.names
        if gone and not name.lower().startswith("_toc"):  # del índice no se avisa: sus líneas siguen ahí
            self.links.add(name)
        return gone

    def _title(self, code: Code) -> None:
        """Un encabezado que copia el último título. Si en este archivo no hay ninguno, el que iba antes; si no, Word pondría un error."""
        called = self.whole.styles_called(code.words[1])
        if called and not called & self.styles:
            plain = not {"\\n", "\\r", "\\w", "\\p", "\\s", "\\t"} & set(code.words)
            code.freeze(next((t for i, t in self.before.titles.items() if i in called), None) if plain else None)

    def _follow(self, code: Code) -> None:
        """La primera «Figura» de este archivo dice su número, y las siguientes cuentan desde él."""
        key = (code.words[1].lower(), next(code.begin.iterancestors(FALLBACK), None) is not None)
        shown = "".join(e.text or "" for e in code.shown).strip()
        if key not in self.numbered and shown.isdecimal() and "\\r" not in code.words and (int(shown) != 1 or "\\c" in code.words):
            code.add(f"\\r {int(shown)}")
        if shown:
            self.numbered.add(key)

    # --- Lo que cuelga del texto ---

    def _attached(self) -> None:
        doc = self.base
        used = _rids(self.root)
        for i in list(used):
            r = doc.rels.get(i)
            if r is None or r.outside or r.target not in doc.names:
                continue
            if r.kind == "diagramData":  # el dibujo de un SmartArt se nombra desde dentro de sus datos
                used |= {e.get("relId") for e in parse(doc.zf.read(r.target)).iter(etree.Element) if e.get("relId")}
            elif r.kind in ("header", "footer") and re.search(rb"instr|anchor=|dataBinding", data := doc.zf.read(r.target)):
                root = parse(data)
                self._settle(root)
                self.changed[r.target] = written(root)
        if self.cited:
            used |= {i for i, r in doc.rels.items() if r.kind == "customXml" and r.target in doc.names
                     and b"officeDocument/2006/bibliography" in doc.zf.read(r.target)[:2000]}
        self.used[doc.main] = used
        for part, root in self.notes.items():
            self.used[part] = _rids(root)
            self.changed[part] = written(root)
        self._people()
        self.changed[doc.main] = written(self.root)

    def _people(self) -> None:
        """De los comentarios se guardan más cosas en otras partes: qué respuesta es de cuál, y quién es cada persona."""
        doc, stories = self.base, (self.body, *self.notes.values())
        comments = next((root for part, root in self.notes.items() if root.tag == q("comments")), None)
        known = {"paraId": {p.get(f"{W14}paraId") for p in comments.iter(q("p"))} if comments is not None else set(), "durableId": set(),
                 "author": {e.get(q("author")) for story in stories for e in story.iter(etree.Element) if e.get(q("author"))}}
        for kind, name in (("commentsExtended", "paraId"), ("commentsIds", "paraId"), ("commentsExtensible", "durableId"), ("people", "author")):
            if (found := doc.part(kind)) is None:
                continue
            part, root = found
            for e in list(root):
                said = {etree.QName(k).localname: v for k, v in e.attrib.items()}
                if said.get(name) not in known[name]:
                    root.remove(e)
                elif kind == "commentsIds":
                    known["durableId"].add(said.get("durableId"))
            if len(root):
                self.kinds.add(kind)
                self.changed[part] = written(root)

    def owned(self, part: str) -> dict[str, Rel]:
        rels = self.base.relations(part)
        if part not in self.used:
            return rels
        return {i: r for i, r in rels.items() if i in self.used[part] or (part == self.base.main and r.kind in self.kinds)}

    def visit(self, part: str) -> None:
        if part == "docProps/app.xml":
            self.changed[part] = re.sub(COUNTS, "", self.base.zf.read(part).decode("utf-8", "replace"), flags=re.S).encode()
        elif any(r.kind == "settings" and r.target == part for r in self.base.rels.values()):
            root = parse(self.base.zf.read(part))
            for name in ("updateFields", *(() if self.variables else ("docVars",))):  # al abrirlo, Word vaciaría el índice
                for e in root.findall(q(name)):
                    root.remove(e)
            self.changed[part] = written(root)


# --- La herramienta ---------------------------------------------------------------------------------------------------


def run(ctx: ToolContext) -> list[dict]:
    [inp] = ctx.inputs
    t, mode = SAID.get(ctx.locale, SAID["es"]), ctx.options.modo
    ctx.work.mkdir(parents=True, exist_ok=True)
    path = modern(ctx, inp, 0, "docx")
    with zipfile.ZipFile(path) as zf:
        if sum(i.file_size for i in zf.infolist() if i.filename.endswith(".xml") and "/embeddings/" not in i.filename) > MAX_XML:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "split_big")
    doc = Text(path, inp.name)
    if not visible(doc.body):
        raise ToolError(ErrorCode.CORRUPT_FILE, "split_no_text")
    ctx.report(0.2, None)
    total, exact = 0, True
    if mode == "titulos":
        parts = _by_headings(doc, ctx.options, ctx.locale)
    elif mode == "saltos":
        parts = _by_breaks(doc)
    elif mode == "secciones":
        parts = _by_sections(doc)
    else:
        parts, total, exact = _by_pages(ctx, doc)
    ctx.report(0.5, None)
    share = Share(ctx.options, ctx.locale)
    for part in parts:
        share.named(part.label)
    outputs = share.outputs(ctx, inp.name, "docx")
    splitter, links = Splitter(doc, parts), 0
    for k, (part, out) in enumerate(zip(parts, outputs, strict=True)):
        ctx.report(0.5 + 0.45 * k / len(parts), None)
        piece = splitter.piece(part)
        piece.gather()
        piece.save(Path(out["path"]))
        links += len(piece.links)
    doc.zf.close()
    notes = [t["one" if len(parts) == 1 and mode != "rangos" else mode].format(n=total, files=len(parts))]
    if not exact:
        notes.append(t["layout"])
    if links:
        notes.append(t["links"].format(n=links))
    return handed_over(ctx, inp.name, outputs, " ".join(notes))
