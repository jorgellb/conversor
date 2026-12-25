"""dividir-powerpoint (D-485): una presentación en varias, con las diapositivas tal como están.

De cada diapositiva va todo lo suyo (diseño, patrón, notas, imágenes, vídeos, comentarios) sin pasar por ningún programa (`opc.py`), y
nada de las demás: ni sus imágenes, ni quién las comentó, ni el historial de cambios que guarda PowerPoint. Un enlace a una
diapositiva que se queda en otro archivo no puede seguir, y se quita.
"""
from __future__ import annotations

import copy
import re
import zipfile
from pathlib import Path

from lxml import etree

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext
from tools.office.antiguos import modern
from tools.office.opc import MC, Fragment, R, Rel, parse, written
from tools.office.unir_powerpoint import MAX_XML, P14, Deck, a, p, rel
from tools.reparto import Share, handed_over, ranges

# Lo que cuelga de la presentación y es de todas. Lo demás se queda fuera: datos de complementos y el historial de cambios, que
# nombra cada diapositiva y a quien la tocó.
SHARED = {"notesMaster", "handoutMaster", "presProps", "viewProps", "theme", "tableStyles", "font", "tags"}
PEOPLE = {"commentAuthors", "authors"}
HIDDEN = re.compile(rb"""<(?:\w+:)?sld\s[^>]*?\bshow\s*=\s*["'](?:0|false)["']""")
COUNTS = r"<(HeadingPairs|TitlesOfParts|Words|Paragraphs|Notes|HiddenSlides|MMClips|HLinks|DigSig)>.*?</\1>"
MAX_OUTPUT = 2 * 1024 ** 3  # el diseño va en todos los archivos: con uno muy pesado y cientos de diapositivas llenarían el disco

NOTES = {
    "es": {"slides": "{n} diapositivas en {files} archivos.", "some": "{n} diapositivas en un archivo.", "single": "1 diapositiva en un archivo.",
           "one": "Todas las diapositivas van en un archivo: no había nada que dividir.",
           "links": "Se han quitado {n} enlace(s) a diapositivas que están en otro archivo.", "hidden": "Diapositivas ocultas que también van: {names}."},
    "en": {"slides": "{n} slides in {files} files.", "some": "{n} slides in one file.", "single": "1 slide in one file.",
           "one": "All the slides go in one file: there was nothing to split.",
           "links": "{n} link(s) to slides that are in another file have been removed.", "hidden": "Hidden slides that are included too: {names}."},
}


class Show(Deck):
    """La presentación que se divide. Sus relaciones se leen una vez: cada archivo vuelve a recorrer el mismo diseño."""

    def __init__(self, path: Path, name: str):
        self.known: dict[str, dict[str, Rel]] = {}
        super().__init__(path, name)

    def relations(self, part: str) -> dict[str, Rel]:
        if part not in self.known:
            self.known[part] = super().relations(part)
        return self.known[part]

    def opened(self) -> None:
        super().opened()
        self.hidden = {r.target for _, r in self.slides if HIDDEN.search(self.zf.read(r.target)[:1 << 16])}


class Piece(Fragment):
    """Una presentación con algunas de las diapositivas."""

    def __init__(self, deck: Show, chosen: list[tuple[str, Rel]]):
        super().__init__(deck)
        self.chosen = chosen
        self.ids = {i for i, _ in chosen}
        self.place = {r.target: n for n, (_, r) in enumerate(chosen, 1)}
        masters = {deck.one(layout, "slideMaster") for part in self.place if (layout := deck.one(part, "slideLayout"))} - {None}
        self.masters = masters or {r.target for r in list(deck.rels.values()) if r.kind == "slideMaster"}
        self.sections = {e.get("id") for e in deck.document.iter(f"{{{P14}}}section") if self.ids & {i.get("id") for i in e.iter(f"{{{P14}}}sldId")}}
        self.shows = {e.get("id") for e in deck.document.iter(p("custShow"))
                      if any((r := deck.rels.get(s.get(rel("id"), ""))) and r.target in self.place for s in e.iter(p("sld")))}
        self.links = 0
        self.said: set[str] = set()  # los datos de los comentarios que van, para saber de quién son
        for part in self.place:
            for r in deck.relations(part).values():
                if r.kind == "comments" and r.target in deck.names:
                    self.said |= {v for e in parse(deck.zf.read(r.target)).iter(etree.Element) for k, v in e.attrib.items() if "uthor" in k}

    def keeps(self, owner: str, r: Rel) -> bool:
        if r.outside or not super().keeps(owner, r):
            return r.outside
        if r.kind == "slide":  # también las que nombran las notas, un menú del patrón o la vista de esquema
            return r.target in self.place
        if owner != self.base.main:
            return True
        return r.target in self.masters if r.kind == "slideMaster" else r.kind in SHARED or (r.kind in PEOPLE and bool(self.said))

    # --- Cambios ---

    def visit(self, part: str) -> None:
        deck, kind = self.base, self.base.type_of(part)
        if part == deck.main:
            self.changed[part] = written(self._presentation())
        elif part == "docProps/app.xml":  # lleva los títulos de todas las diapositivas y sus enlaces
            data = re.sub(COUNTS, "", deck.zf.read(part).decode("utf-8", "replace"), flags=re.S)
            self.changed[part] = re.sub(r"<Slides>\d*</Slides>", f"<Slides>{len(self.place)}</Slides>", data).encode()
        elif kind.endswith("+xml") or part.endswith(".xml"):
            gone = {i for i in deck.relations(part) if i not in self.rels[part]}
            data = deck.zf.read(part)
            people = kind.endswith(("commentAuthors+xml", "powerpoint.authors+xml"))
            if not (gone or people or part in self.place or b"ZmObj" in data or b"customshow" in data or kind.endswith("presProps+xml")):
                return
            root = parse(data)
            self._unlink(root, gone)
            self._zooms(root)
            if part in self.place:
                self._slide(root, self.place[part])
            elif people:
                for e in list(root):
                    if e.get("id") not in self.said:
                        root.remove(e)
            elif kind.endswith("presProps+xml"):  # qué diapositivas se proyectan o se imprimen
                for e in [e for e in root.iter(p("sldRg"), p("custShow")) if e.tag == p("sldRg") or e.get("id") not in self.shows]:
                    e.getparent().replace(e, etree.Element(p("sldAll")))
            self.changed[part] = written(root)

    def _unlink(self, root, gone: set[str]) -> None:
        """Quita lo que apuntaba a una parte que no va: con el enlace roto, PowerPoint da el archivo por dañado."""
        for e in list(root.iter(etree.Element)):
            show = re.match(r"ppaction://customshow\?id=(\d+)", e.get("action") or "")
            if (show and show[1] not in self.shows) or any(k.startswith(f"{{{R}}}") and v in gone for k, v in e.attrib.items()):
                self.links += etree.QName(e).localname.startswith("hlink")
                if (parent := e.getparent()) is not None:
                    parent.remove(e)
        for name in ("custDataLst", "sldLst"):
            for e in [e for e in root.iter(p(name)) if not len(e) and e.getparent() is not None]:
                e.getparent().remove(e)

    def _zooms(self, root) -> None:
        """Un zoom a una diapositiva o a una sección que no está se queda con su imagen, la que enseñan las versiones antiguas."""
        for e in list(root.iter(f"{{{MC}}}AlternateContent")):
            target = next((x for x in e.iter(etree.Element) if etree.QName(x).localname.endswith("ZmObj")), None)
            if target is None or (target.get("sldId") in self.ids if target.get("sldId") else target.get("sectionId") in self.sections):
                continue
            other = e.find(f"{{{MC}}}Fallback")
            for x in list(other) if other is not None else ():
                e.addprevious(x)
            e.getparent().remove(e)
            self.links += 1

    def _slide(self, root, n: int) -> None:
        if not (self.place.keys() - self.base.hidden):  # con todas ocultas, al proyectar el archivo no se vería nada
            root.attrib.pop("show", None)
        first = int(self.base.document.get("firstSlideNum") or 1)
        for e in root.iter(a("fld")):
            text = e.find(a("t"))
            if e.get("type") == "slidenum" and text is not None:
                text.text = str(first + n - 1)

    def _presentation(self):
        root = copy.deepcopy(self.base.document)
        chosen = {(i, rid) for i, r in self.chosen for rid, x in self.base.rels.items() if x is r}
        for e in list(root.iterfind(f"{p('sldIdLst')}/{p('sldId')}")):
            if (e.get("id", ""), e.get(rel("id"))) not in chosen:
                e.getparent().remove(e)
        self._unlink(root, {i for i in self.base.rels if i not in self.rels[self.base.main]})
        for e in [e for e in root.iter(p("custShow")) if e.get("id") not in self.shows]:
            e.getparent().remove(e)
        for e in [e for e in root.iter(f"{{{P14}}}sldId") if e.get("id") not in self.ids]:
            e.getparent().remove(e)
        for e in [e for e in root.iter(f"{{{P14}}}section") if e.get("id") not in self.sections]:
            e.getparent().remove(e)
        for e in [e for e in root.iter(p("custShowLst"), f"{{{P14}}}sectionLst") if not len(e)]:
            holder = e.getparent()  # la lista de secciones va en su `ext`
            (e if holder is root else holder).getparent().remove(e if holder is root else holder)
        return root


# --- Qué diapositivas van en cada archivo -----------------------------------------------------------------------------


def _sections(deck: Show) -> list[tuple[str, list[int]]]:
    """Las diapositivas de cada sección. Una que no esté en ninguna va con la de delante."""
    named = deck.sections()
    where = {i: n for n, (_, ids) in enumerate(named) for i in ids}
    found: dict[int, list[int]] = {}
    last = min((where[i] for i, _ in deck.slides if i in where), default=0)
    for k, (i, _) in enumerate(deck.slides):
        last = where.get(i, last)
        found.setdefault(last, []).append(k)
    if len(found) < 2:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "split_no_sections")
    wide = len(str(len(found)))
    return [(f"{str(n).zfill(wide)} {named[s][0]}", slides) for n, (s, slides) in enumerate(found.items(), 1)]


def _groups(deck: Show, options) -> list[tuple[str, list[int]]]:
    total, mode = len(deck.slides), options.modo
    if total < 2:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "split_one_slide" if total else "split_no_slides")
    if mode == "secciones":
        return _sections(deck)
    if mode == "rangos":
        return ranges(options.rangos, total)
    if mode == "partes":
        count = min(options.partes, total)
        parts = [[k for k in range(total) if k * count // total == n] for n in range(count)]
    else:
        each = options.diapositivas if mode == "cada" else 1
        parts = [list(range(k, min(k + each, total))) for k in range(0, total, each)]
    return [(str(n).zfill(len(str(len(parts)))), part) for n, part in enumerate(parts, 1)]


def run(ctx: ToolContext) -> list[dict]:
    [inp] = ctx.inputs
    t = NOTES.get(ctx.locale, NOTES["es"])
    ctx.work.mkdir(parents=True, exist_ok=True)
    path = modern(ctx, inp, 0, "pptx")
    with zipfile.ZipFile(path) as zf:
        if sum(i.file_size for i in zf.infolist() if i.filename.endswith(".xml") and "/embeddings/" not in i.filename) > MAX_XML:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "split_big")
    deck = Show(path, inp.name)
    groups = _groups(deck, ctx.options)
    share = Share(ctx.options, ctx.locale)
    for label, _ in groups:
        share.named(label)
    outputs = share.outputs(ctx, inp.name, "pptx")
    links = size = 0
    for k, ((_, places), out) in enumerate(zip(groups, outputs, strict=True)):
        ctx.report(0.3 + 0.65 * k / len(groups), None)
        piece = Piece(deck, [deck.slides[n] for n in places])
        piece.gather()
        piece.save(Path(out["path"]))
        links += piece.links
        size += Path(out["path"]).stat().st_size
        if size > MAX_OUTPUT:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "split_heavy")
    deck.zf.close()
    slides = sorted({n for _, places in groups for n in places})
    if len(groups) > 1:
        notes = [t["slides"].format(n=len(slides), files=len(groups))]
    elif len(slides) == len(deck.slides):
        notes = [t["one"]]
    else:
        notes = [t["some" if len(slides) > 1 else "single"].format(n=len(slides))]
    if links:
        notes.append(t["links"].format(n=links))
    if hidden := [str(n + 1) for n in slides if deck.slides[n][1].target in deck.hidden]:
        notes.append(t["hidden"].format(names=", ".join(hidden[:20]) + ("…" if len(hidden) > 20 else "")))
    return handed_over(ctx, inp.name, outputs, " ".join(notes))
