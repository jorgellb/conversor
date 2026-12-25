"""unir-powerpoint (D-479): varias presentaciones en una, cada una con su diseño o todas con el de la primera.

Una presentación admite varios patrones, así que cada diapositiva se lleva con su diseño, su patrón y su tema sin convertir nada
(`opc.py`); si dos traen el mismo patrón, se comparte. Lo que solo puede ser uno es el tamaño de la diapositiva y el estilo de los
cuadros de texto: el contenido se ajusta al tamaño de la primera y el estilo se escribe en los cuadros que lo heredaban.

PPT y ODP pasan antes por LibreOffice (`antiguos.modern`).
"""
from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path

from lxml import etree

from tools.base import ToolContext
from tools.office.antiguos import modern, to_merge
from tools.office.opc import MC, A, Bundle, Package, R, Rel, parse, spell_out_chart, written

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
PML = "application/vnd.openxmlformats-officedocument.presentationml"
P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
SECTIONS = "{521415D9-36F7-43E2-AB2F-B90AF26B5E84}"
MAX_XML = 80 * 1024 * 1024
ORDER = ("sldMasterIdLst", "notesMasterIdLst", "handoutMasterIdLst", "sldIdLst", "sldSz", "notesSz", "smartTags", "embeddedFontLst", "custShowLst",
         "photoAlbum", "custDataLst", "kinsoku", "defaultTextStyle", "modifyVerifier", "extLst")
FIRST_MASTER_ID = 2_147_483_648  # los de patrones y diseños comparten numeración y empiezan aquí (ECMA-376, 19.7.12)
SAME_SIZE = 0.004  # 12192000 y 12193587 son el mismo tamaño, redondeado por programas distintos
LEVELS = [f"lvl{n}pPr" for n in range(1, 10)]
RPR = ("ln", "noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill", "effectLst", "effectDag", "highlight", "uLnTx", "uLn", "uFillTx",
       "uFill", "latin", "ea", "cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst")


PLAIN = (f'<p:defaultTextStyle xmlns:p="{P}" xmlns:a="{A}">' + "".join(
    f'<a:{level}{f' marL="{n * 457_200}"' if n else ""} algn="l"><a:defRPr sz="1800"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/>'
    f"</a:defRPr></a:{level}>" for n, level in enumerate(LEVELS)) + "</p:defaultTextStyle>").encode()


def p(name: str) -> str:
    return f"{{{P}}}{name}"


def a(name: str) -> str:
    return f"{{{A}}}{name}"


def rel(name: str) -> str:
    return f"{{{R}}}{name}"


def _place(root, tag: str):
    """El hijo de la presentación con ese nombre; si no está, se crea en su sitio."""
    e = root.find(p(tag))
    if e is None:
        e = etree.Element(p(tag))
        later = {p(n) for n in ORDER[ORDER.index(tag) + 1:]}
        root.insert(next((i for i, c in enumerate(root) if c.tag in later), len(root)), e)
    return e


class Deck(Package):
    touched = ("commentAuthors", "authors", "tableStyles")

    def opened(self) -> None:
        if self.document.tag != p("presentation"):
            raise ValueError("no es una presentación")
        size = self.document.find(p("sldSz"))
        self.size = (int(size.get("cx", "0")), int(size.get("cy", "0"))) if size is not None else (9_144_000, 6_858_000)
        if min(self.size) <= 0:
            raise ValueError("sin tamaño")
        self.slides: list[tuple[str, Rel]] = []
        for e in self.document.iterfind(f"{p('sldIdLst')}/{p('sldId')}"):
            r = self.rels.get(e.get(rel("id"), ""))
            if r and r.target in self.names and not r.external:
                self.slides.append((e.get("id", ""), r))
        self.text_style = self.document.find(p("defaultTextStyle"))
        if self.text_style is None:  # manda el del patrón para «lo demás», y si tampoco lo hay, el de serie
            master = next((r.target for r in self.rels.values() if r.kind == "slideMaster" and r.target in self.names), None)
            self.text_style = parse(self.zf.read(master)).find(f"{p('txStyles')}/{p('otherStyle')}") if master else None
        if self.text_style is None or not len(self.text_style):
            self.text_style = parse(PLAIN)

    def one(self, part: str, kind: str) -> str | None:
        """La parte de ese tipo que cuelga de otra: el diseño de una diapositiva, el patrón de un diseño."""
        return next((r.target for r in self.relations(part).values() if r.kind == kind and r.target in self.names), None)

    def sections(self) -> list[tuple[str, list[str]]]:
        found = []
        for e in self.document.iter(f"{{{P14}}}section"):
            found.append((e.get("name", ""), [i.get("id", "") for i in e.iter(f"{{{P14}}}sldId")]))
        return found


# --- Tamaño -----------------------------------------------------------------------------------------------------------


class Fit:
    """Cómo entra una diapositiva de un tamaño en otra: a escala, sin deformarse y centrada."""

    def __init__(self, own: tuple[int, int], base: tuple[int, int]):
        self.own, self.base = own, base
        self.f = min(base[0] / own[0], base[1] / own[1])
        self.dx, self.dy = (base[0] - own[0] * self.f) / 2, (base[1] - own[1] * self.f) / 2

    @staticmethod
    def needed(own: tuple[int, int], base: tuple[int, int]) -> bool:
        return any(abs(o / b - 1) > SAME_SIZE for o, b in zip(own, base, strict=True))

    def _scale(self, e, *names: str) -> None:
        for name in names:
            if re.fullmatch(r"-?\d+", e.get(name) or ""):
                e.set(name, str(round(int(e.get(name)) * self.f)))

    def _frame(self, xfrm, move: bool = True) -> None:
        for e in xfrm:
            if e.tag == a("off"):
                for name, plus in (("x", self.dx), ("y", self.dy)):
                    if re.fullmatch(r"-?\d+", e.get(name) or ""):
                        e.set(name, str(round(int(e.get(name)) * self.f + (plus if move else 0))))
            elif e.tag == a("ext"):
                self._scale(e, "cx", "cy")

    def _place(self, xfrm, shape, design: bool) -> None:
        """A escala, y lo que llegaba al borde de la diapositiva sigue llegando: una franja del diseño que cruza la de 4:3 no se
        queda a medias en la panorámica. Con texto o una imagen no se estira: la imagen del diseño que tocaba un lado se arrima a él."""
        off, ext = xfrm.find(a("off")), xfrm.find(a("ext"))
        turned = int(xfrm.get("rot") or 0) % 10_800_000 != 0
        was = [(int(off.get(n) or 0), int(ext.get(c) or 0)) for n, c in (("x", "cx"), ("y", "cy"))] if off is not None and ext is not None else None
        self._frame(xfrm)
        if was is None or turned or any(t.text and t.text.strip() for t in shape.iter(a("t"))) or shape.find(f".//{p('ph')}") is not None:
            return
        picture = shape.tag == p("pic") or next(shape.iter(p("pic")), None) is not None
        for (start, length), own, base, at, size, gap in zip(was, self.own, self.base, ("x", "y"), ("cx", "cy"), (self.dx, self.dy), strict=True):
            if gap < 1:
                continue
            first, last = start <= own * 0.01, start + length >= own * 0.99
            now, wide = int(off.get(at)), int(ext.get(size))
            if picture:
                if design and first != last:
                    off.set(at, str(round(now - gap if first else now + gap)))
            elif first and last or design and (first or last):
                begin = now - gap if first else now
                off.set(at, str(round(begin)))
                ext.set(size, str(round((now + wide + gap if last else now + wide) - begin)))

    def _tree(self, parent, design: bool = False) -> None:
        """Solo lo que cuelga de la diapositiva: lo de dentro de un grupo sigue al grupo."""
        for e in parent:
            if not isinstance(e.tag, str):
                continue
            if etree.QName(e).namespace == MC or e.tag in (p("oleObj"), p("embed")):
                self._tree(e, design)
            elif e.tag == p("grpSp"):
                for xfrm in e.iterfind(f"{p('grpSpPr')}/{a('xfrm')}"):
                    self._place(xfrm, e, design)
            elif e.tag == p("graphicFrame"):
                for xfrm in e.iterfind(p("xfrm")):
                    self._frame(xfrm)
                for data in e.iterfind(f"{a('graphic')}/{a('graphicData')}"):
                    self._tree(data)
            else:
                # El de una tinta («contentPart») lleva el espacio de nombres de PowerPoint 2010.
                for xfrm in [*e.iterfind(f"{p('spPr')}/{a('xfrm')}"), *e.iterfind("{*}xfrm")]:
                    self._place(xfrm, e, design)

    def text(self, root) -> None:
        """Lo que no crece con su marco: letras, sangrías, márgenes, líneas y celdas."""
        for e in root.iter(etree.Element):
            tag = etree.QName(e).localname
            if tag in ("rPr", "defRPr", "endParaRPr"):
                if (e.get("sz") or "").isdigit():
                    e.set("sz", str(max(100, round(int(e.get("sz")) * self.f / 10) * 10)))
                self._scale(e, "spc")
            elif tag == "spcPts":
                self._scale(e, "val")
            elif tag == "bodyPr":
                self._margins(e, ("lIns", "tIns", "rIns", "bIns"), self._own_margins(e, root))
                self._scale(e, "spcCol")
            elif tag == "tc" and e.tag == a("tc"):
                pr = e.find(a("tcPr"))
                if pr is None:
                    pr = etree.Element(a("tcPr"))
                    e.insert(next((i for i, c in enumerate(e) if c.tag == a("extLst")), len(e)), pr)
                self._margins(pr, ("marL", "marT", "marR", "marB"), True)
            elif tag == "pPr" or tag in LEVELS:
                self._scale(e, "marL", "marR", "indent", "defTabSz")
            elif tag == "tab":
                self._scale(e, "pos")
            elif tag in ("ln", "lnL", "lnR", "lnT", "lnB", "lnTlToBr", "lnBlToTr", "gridCol"):
                self._scale(e, "w")
            elif tag == "tr" and e.tag == a("tr"):
                self._scale(e, "h")
            elif tag in ("outerShdw", "innerShdw", "glow", "softEdge", "reflection", "blur"):
                self._scale(e, "blurRad", "dist", "rad")

    @staticmethod
    def _own_margins(body, root) -> bool:
        """Si los márgenes que no diga son los de serie: en un cuadro o una forma sí; en un hueco del diseño los pone el patrón."""
        text = body.getparent()
        if etree.QName(text).localname != "txBody" or text.getparent().tag == a("tc"):
            return False
        return root.tag == p("sldMaster") or text.getparent().find(f"{p('nvSpPr')}/{p('nvPr')}/{p('ph')}") is None

    def _margins(self, e, names: tuple[str, ...], usual: bool) -> None:
        """Los márgenes de dentro de un cuadro o una celda. Los de serie no están escritos en ningún sitio y también cambian."""
        self._scale(e, *names)
        for name, value in zip(names, (91_440, 45_720, 91_440, 45_720), strict=True):
            if usual and e.get(name) is None:
                e.set(name, str(round(value * self.f)))

    def slide(self, root) -> None:
        tree = root.find(f"{p('cSld')}/{p('spTree')}")
        if tree is not None:
            self._tree(tree, root.tag != p("sld"))
        self.text(root)


# --- Estilo de los cuadros de texto -----------------------------------------------------------------------------------


def _same(one, other) -> bool:
    def content(e) -> bytes:  # sin el propio elemento, que puede ser el de la presentación o el del patrón
        return b"".join(etree.tostring(c, method="c14n", exclusive=True, with_tail=False) for c in e if c.tag != a("extLst"))

    return content(one) == content(other)


# Lo que vale cada dato de un párrafo o de su letra si nadie lo dice, y el orden en el que van dentro.
UNSAID = {"marL": "0", "marR": "0", "indent": "0", "algn": "l", "defTabSz": "914400", "rtl": "0", "eaLnBrk": "1", "latinLnBrk": "0", "hangingPunct": "1",
          "fontAlgn": "auto"}
UNSAID_LETTERS = {"sz": "1800", "b": "0", "i": "0", "u": "none", "strike": "noStrike", "kern": "0", "cap": "none", "spc": "0", "baseline": "0"}
PPR = [("lnSpc",), ("spcBef",), ("spcAft",), ("buClrTx", "buClr"), ("buSzTx", "buSzPct", "buSzPts"), ("buFontTx", "buFont"),
       ("buNone", "buAutoNum", "buChar", "buBlip"), ("tabLst",), ("defRPr",), ("extLst",)]
UNSAID_PARTS = [f'<a:lnSpc xmlns:a="{A}"><a:spcPct val="100000"/></a:lnSpc>', *(f'<a:{n} xmlns:a="{A}"><a:spcPts val="0"/></a:{n}>' for n in ("spcBef", "spcAft")),
                *(f'<a:{n} xmlns:a="{A}"/>' for n in ("buClrTx", "buSzTx", "buFontTx", "buNone", "tabLst"))]


def _level(style, level: str):
    """El nivel de un estilo de texto, creado en su sitio si no estaba."""
    own = style.find(a(level))
    if own is None:
        own = etree.Element(a(level))
        later = {a(n) for n in LEVELS[LEVELS.index(level) + 1:]} | {a("extLst")}
        style.insert(next((i for i, c in enumerate(style) if c.tag in later), len(style)), own)
    return own


def _part(paragraph, n: int):
    return next((e for name in PPR[n] if (e := paragraph.find(a(name))) is not None), None)


def _add_part(paragraph, n: int, part) -> None:
    later = {a(name) for names in PPR[n + 1:] for name in names}
    paragraph.insert(next((i for i, c in enumerate(paragraph) if c.tag in later), len(paragraph)), part)


def _letters(paragraph):
    mine = paragraph.find(a("defRPr"))
    if mine is None:
        mine = etree.Element(a("defRPr"))
        _add_part(paragraph, 8, mine)
    return mine


def _spoken(own, base):
    """El estilo de texto de una presentación con lo que calla y el de la primera dice: si no se escribe, sus cuadros toman de
    aquella el interlineado, los tabuladores o la alineación."""
    own = copy.deepcopy(own)
    for level in LEVELS:
        other = base.find(a(level))
        other = etree.Element(a(level)) if other is None else other
        mine = _level(own, level)
        for name in {"defTabSz", *other.attrib} & UNSAID.keys():
            if mine.get(name) is None:
                mine.set(name, UNSAID[name])
        for n, plain in enumerate(UNSAID_PARTS):
            if _part(other, n) is not None and _part(mine, n) is None:
                _add_part(mine, n, etree.fromstring(plain))
        said, letters = other.find(a("defRPr")), _letters(mine)
        for name in {"sz", *(said.attrib if said is not None else ())} & UNSAID_LETTERS.keys():
            if letters.get(name) is None:
                letters.set(name, UNSAID_LETTERS[name])
    return own


def _inherit(style, defaults, plain: bool, colors: bool) -> None:
    """Completa un `lstStyle` con lo que el cuadro tomaba del estilo de la presentación; lo que ya decía manda."""
    for level in LEVELS:
        source = defaults.find(a(level))
        if source is None:
            continue
        own = _level(style, level)
        for name, value in source.attrib.items():
            if own.get(name) is None:
                own.set(name, value)
        for n in range(len(UNSAID_PARTS)):  # interlineado, viñeta, tabuladores
            if (e := _part(source, n)) is not None and _part(own, n) is None:
                _add_part(own, n, copy.deepcopy(e))
        letters = source.find(a("defRPr"))
        if letters is None:
            continue
        mine = _letters(own)
        for name, value in letters.attrib.items():
            if mine.get(name) is None and name in UNSAID_LETTERS:
                mine.set(name, value)
        if not plain:
            continue
        for e in letters:
            tag = etree.QName(e).localname
            fill = tag.endswith("Fill")
            if tag not in RPR or (fill and not colors) or mine.find(e.tag) is not None or (fill and any(etree.QName(c).localname.endswith("Fill") for c in mine)):
                continue
            at = RPR.index(tag)
            mine.insert(next((i for i, c in enumerate(mine) if etree.QName(c).localname in RPR[at + 1:]), len(mine)), copy.deepcopy(e))


def _keep_defaults(root, defaults) -> None:
    """En los cuadros de texto y las tablas que no son del diseño, que heredan del estilo de la presentación."""
    for body in [*root.iter(p("txBody")), *root.iter(a("txBody"))]:
        shape = body.getparent()
        table = shape.tag == a("tc")
        if not table and shape.find(f"{p('nvSpPr')}/{p('nvPr')}/{p('ph')}") is not None:
            continue
        style = body.find(a("lstStyle"))
        if style is None:
            style = etree.Element(a("lstStyle"))
            body.insert(1 if len(body) and body[0].tag == a("bodyPr") else 0, style)
        # La letra y el color que da el estilo de una forma o de una tabla mandan sobre los de la presentación.
        plain = not table and shape.find(p("style")) is None
        _inherit(style, defaults, plain, plain)


# --- Montaje ----------------------------------------------------------------------------------------------------------


class Decks(Bundle):
    def __init__(self, first: Deck, options):
        super().__init__(first)
        self.o = options
        self.slide_ids = [int(i) for i, _ in first.slides if i.isdigit()] or [255]
        self.slide_list = _place(first.document, "sldIdLst")
        self.masters = _place(first.document, "sldMasterIdLst")
        self.master_id = FIRST_MASTER_ID - 1
        self.known: dict[bytes, dict[bytes, str]] = {}  # patrones ya puestos: su huella → la de cada diseño y su parte
        for r in first.rels.values():
            if r.kind == "slideMaster" and r.target in first.names:
                root = parse(first.zf.read(r.target))
                self._reserve(root.iterfind(f"{p('sldLayoutIdLst')}/{p('sldLayoutId')}"))
                key, layouts = self._print(first, r.target, None)
                self.known.setdefault(key, layouts)
        self._reserve(self.masters)
        self.notes = next((r.target for r in first.rels.values() if r.kind == "notesMaster" and r.target in first.names), None)
        self.deck: tuple = (first, None, None)  # la que se añade, cómo se ajusta y su estilo de texto
        self.authors: dict[str, str] = {}
        self.copied_as: dict[str, str] = {}  # con el aspecto de la primera: cada diseño y el que lo sustituye
        self.section_list: list[tuple[str, list[str]]] = []
        self._sections(first, {i: i for i, _ in first.slides})

    def _reserve(self, items) -> None:
        self.master_id = max([self.master_id, *(int(e.get("id")) for e in items if (e.get("id") or "").isdigit())])

    # --- Patrones ---

    @staticmethod
    def _print(deck: Deck, master: str, fit: Fit | None) -> tuple[bytes, dict[bytes, str]]:
        """La huella de un patrón con todo lo suyo. Veinte presentaciones de una empresa suelen traer la misma plantilla."""
        def content(part: str, seen: set[str]) -> bytes:
            seen.add(part)
            data = deck.zf.read(part)
            if part == master:  # los números de sus diseños cambian al juntar
                data = re.sub(rb"<p:sldLayoutIdLst>.*?</p:sldLayoutIdLst>", b"", data, flags=re.S)
            h = hashlib.sha256(data)
            for r in sorted(deck.relations(part).values(), key=lambda r: (r.kind, r.target)):
                if r.target in deck.names and r.target not in seen and r.kind not in ("slideLayout", "slideMaster"):
                    h.update(content(r.target, seen))
            return h.digest()

        layouts = {content(r.target, set()): r.target for r in deck.relations(master).values() if r.kind == "slideLayout" and r.target in deck.names}
        whole = hashlib.sha256(content(master, set()) + b"".join(sorted(layouts)) + (f"{fit.f:.4f}".encode() if fit else b""))
        return whole.digest(), layouts

    def _add_master(self, deck: Deck, master: str, k: int, done: dict[str, str], fit: Fit | None) -> None:
        key, layouts = self._print(deck, master, fit)
        if key in self.known:
            done[master] = ""  # no se usa: las diapositivas apuntan a los diseños
            done.update({part: self.known[key][print_] for print_, part in layouts.items()})
            return
        new = self.copy(deck, master, k, done)
        root = parse(self.changed[new])
        for e in root.iterfind(f"{p('sldLayoutIdLst')}/{p('sldLayoutId')}"):
            self.master_id += 1
            e.set("id", str(self.master_id))
        self.changed[new] = written(root)
        self.known[key] = {print_: done[part] for print_, part in layouts.items()}
        self.master_id += 1
        e = etree.SubElement(self.masters, p("sldMasterId"))
        e.set("id", str(self.master_id))
        kind = next((r.type for r in deck.rels.values() if r.kind == "slideMaster"), f"{R}/slideMaster")
        e.set(rel("id"), self.add_rel(self.base.main, Rel("slideMaster", kind, new, False)))

    def _adopt(self, deck: Deck, slide: str, done: dict[str, str]) -> None:
        """El diseño de la primera que corresponde al de una diapositiva: el del mismo tipo, o el del mismo nombre."""
        layout = deck.one(slide, "slideLayout")
        if layout is None or layout in done:
            return
        own = parse(deck.zf.read(layout))
        best, score = None, -1
        for part in self._own_layouts():
            other = parse(self.base.zf.read(part))
            names = [(r.find(p("cSld")).get("name") or "").strip().lower() for r in (own, other)]
            points = 4 * (own.get("type") is not None and own.get("type") == other.get("type")) + 2 * (names[0] == names[1]) + (other.get("type") == "obj")
            if points > score:
                best, score = part, points
        if best:
            done[layout] = best

    def _own_layouts(self) -> list[str]:
        first = next((r.target for r in self.base.rels.values() if r.kind == "slideMaster"), None)
        return [r.target for r in self.base.relations(first).values() if r.kind == "slideLayout" and r.target in self.base.names] if first else []

    # --- Contenido ---

    def edited(self, pkg: Deck, part: str, kind: str) -> bytes | None:
        deck, fit, defaults = self.deck
        if kind.startswith(PML) and kind.endswith(("slide+xml", "slideLayout+xml", "slideMaster+xml")):
            root = parse(pkg.zf.read(part))
            if self.o.aspecto == "primero" and kind.endswith("slide+xml"):
                self._keep_places(pkg, part, root)
            if defaults is not None:
                _keep_defaults(root, defaults)
            if fit:
                fit.slide(root)
            return written(root)
        if kind.endswith("drawingml.chart+xml") and pkg.from_2007:
            root = parse(pkg.zf.read(part))
            spell_out_chart(root)
            if fit:
                fit.text(root)
            return written(root)
        if fit and kind.endswith(("drawingml.chart+xml", "drawingml.chartshapes+xml", "drawingml.diagramData+xml", "ms-office.drawingml.diagramDrawing+xml")):
            root = parse(pkg.zf.read(part))
            fit.text(root)
            if kind.endswith("diagramDrawing+xml"):
                for xfrm in root.iter(a("xfrm"), "{http://schemas.microsoft.com/office/drawing/2008/diagram}txXfrm"):
                    fit._frame(xfrm, move=False)
            return written(root)
        if kind == f"{PML}.comments+xml" and self.authors:
            root = parse(pkg.zf.read(part))
            for e in root.iter(p("cm")):
                e.set("authorId", self.authors.get(e.get("authorId", ""), e.get("authorId", "0")))
            return written(root)
        return None

    def _keep_places(self, deck: Deck, slide: str, root) -> None:
        """Un hueco que el diseño de la primera no tiene se queda sin sitio: se escribe el que tenía."""
        layout = deck.one(slide, "slideLayout")
        master = deck.one(layout, "slideMaster") if layout else None
        new = self.copied_as.get(layout or "")
        if layout is None or new is None:
            return
        theirs = [parse(deck.zf.read(part)) for part in (layout, master) if part]
        ours = parse(self.base.zf.read(new))

        def holes(tree) -> list[tuple[str, str, object]]:
            return [(e.get("type", "obj"), e.get("idx", "0"), e.getparent().getparent().getparent()) for e in tree.iter(p("ph"))]

        def match(kind: str, idx: str, options: list) -> object | None:
            same = {"ctrTitle": "title", "title": "title", "subTitle": "body", "body": "body", "obj": "body"}
            exact = next((s for t, i, s in options if i == idx and same.get(t, t) == same.get(kind, kind)), None)
            return exact if exact is not None else next((s for t, i, s in options if same.get(t, t) == same.get(kind, kind)), None)

        mine = holes(ours)
        for kind, idx, shape in holes(root):
            place = shape.find(p("spPr"))
            if place is None or place.find(a("xfrm")) is not None:
                continue
            if any(i == idx for _, i, _ in mine) or (kind in ("title", "ctrTitle") and match(kind, idx, mine) is not None):
                continue
            for tree in theirs:
                old = match(kind, idx, holes(tree))
                xfrm = old.find(f"{p('spPr')}/{a('xfrm')}") if old is not None else None
                if xfrm is not None:
                    place.insert(0, copy.deepcopy(xfrm))
                    break

    def add(self, deck: Deck, k: int) -> None:
        fit = Fit(deck.size, self.base.size) if Fit.needed(deck.size, self.base.size) else None
        defaults = _spoken(deck.text_style, self.base.text_style) if fit or not _same(deck.text_style, self.base.text_style) else None
        self.deck = (deck, fit, defaults)
        done: dict[str, str] = {}
        self._add_authors(deck, k, done)
        self._add_notes(deck, k, done)
        ids = {}
        for old, r in deck.slides:
            layout = deck.one(r.target, "slideLayout")
            if self.o.aspecto == "primero":
                self._adopt(deck, r.target, done)
                self.copied_as = done
            elif layout and layout not in done and (master := deck.one(layout, "slideMaster")):
                self._add_master(deck, master, k, done, fit)
            e = etree.SubElement(self.slide_list, p("sldId"))
            self.slide_ids.append(max(self.slide_ids) + 1)
            ids[old] = str(self.slide_ids[-1])
            e.set("id", ids[old])
            e.set(rel("id"), self.add_rel(self.base.main, Rel(r.kind, r.type, self.copy(deck, r.target, k, done), False)))
        self._sections(deck, ids)
        self._add_table_styles(deck, k, done)
        self._add_fonts(deck, k, done)

    def _sections(self, deck: Deck, ids: dict[str, str]) -> None:
        """Cada presentación en su sección, o en las que ya tenía: así se encuentra y se mueve entera."""
        found = [(name, [ids[i] for i in old if i in ids]) for name, old in deck.sections()]
        placed = {i for _, new in found for i in new}
        rest = [i for i in ids.values() if i not in placed]
        self.section_list += [*found, (Path(deck.name).stem, rest)] if rest or not found else found

    def _add_notes(self, deck: Deck, k: int, done: dict[str, str]) -> None:
        """Solo puede haber un patrón de notas."""
        r = next((r for r in deck.rels.values() if r.kind == "notesMaster" and r.target in deck.names), None)
        if r is None:
            return
        if self.notes is None:
            self.notes = self.copy(deck, r.target, k, done)
            e = etree.SubElement(_place(self.base.document, "notesMasterIdLst"), p("notesMasterId"))
            e.set(rel("id"), self.add_rel(self.base.main, Rel(r.kind, r.type, self.notes, False)))
        done[r.target] = self.notes

    def _shared(self, deck: Deck, kind: str, k: int, done: dict[str, str]):
        """Una parte del archivo entero que está en los dos: la de la primera, para añadirle, y la de esta. Si solo está aquí, se copia."""
        theirs = next((r for r in deck.rels.values() if r.kind == kind and r.target in deck.names), None)
        if theirs is None:
            return None
        ours = next((r.target for r in self.rels[self.base.main].values() if r.kind == kind), None)
        if ours is None:
            self.add_rel(self.base.main, Rel(theirs.kind, theirs.type, self.copy(deck, theirs.target, k, done), False))
            return None
        data = self.changed.get(ours)
        if data is None:
            pkg, part = self.copied.get(ours, (self.base, ours))
            data = pkg.zf.read(part)
        return ours, parse(data), parse(deck.zf.read(theirs.target))

    def _add_authors(self, deck: Deck, k: int, done: dict[str, str]) -> None:
        self.authors = {}
        if found := self._shared(deck, "commentAuthors", k, done):
            part, ours, theirs = found
            last = max([-1, *(int(e.get("id")) for e in ours if (e.get("id") or "").isdigit())])
            for e in list(theirs):
                last += 1
                self.authors[e.get("id", "")] = str(last)
                e.set("id", str(last))
                ours.append(e)
            self.changed[part] = written(ours)
        if found := self._shared(deck, "authors", k, done):  # los comentarios de ahora: cada persona con su identificador
            part, ours, theirs = found
            known = {e.get("id") for e in ours}
            ours.extend([e for e in theirs if e.get("id") not in known])
            self.changed[part] = written(ours)

    def _add_table_styles(self, deck: Deck, k: int, done: dict[str, str]) -> None:
        if found := self._shared(deck, "tableStyles", k, done):
            part, ours, theirs = found
            known = {e.get("styleId") for e in ours}
            ours.extend([e for e in theirs if e.get("styleId") not in known])
            self.changed[part] = written(ours)

    def _add_fonts(self, deck: Deck, k: int, done: dict[str, str]) -> None:
        for e in deck.document.iterfind(f"{p('embeddedFontLst')}/{p('embeddedFont')}"):
            face = e.find(p("font"))
            ours = _place(self.base.document, "embeddedFontLst")
            if face is None or any((o := f.find(p("font"))) is not None and o.get("typeface") == face.get("typeface") for f in ours):
                continue
            new = copy.deepcopy(e)
            for way in list(new):
                if (i := way.get(rel("id"))) is None:
                    continue
                r = deck.rels.get(i)
                if r is None or r.target not in deck.names:
                    new.remove(way)
                    continue
                way.set(rel("id"), self.add_rel(self.base.main, Rel(r.kind, r.type, self.copy(deck, r.target, k, done), False)))
            ours.append(new)

    def merge(self, others: list[Deck], report=lambda k: None) -> None:
        for k, deck in enumerate(others, 2):
            self.add(deck, k)
            report(k)
        document = self.base.document
        if (fonts := document.find(p("embeddedFontLst"))) is not None and not len(fonts):
            document.remove(fonts)
        extensions = _place(document, "extLst")
        for e in list(extensions):
            if e.get("uri") == SECTIONS:
                extensions.remove(e)
        ext = etree.Element(p("ext"))
        ext.set("uri", SECTIONS)
        extensions.insert(0, ext)
        sections = etree.SubElement(ext, f"{{{P14}}}sectionLst", nsmap={"p14": P14})
        for n, (name, ids) in enumerate(self.section_list):
            e = etree.SubElement(sections, f"{{{P14}}}section", name=name)
            digest = hashlib.sha256(f"{n} {name} {ids}".encode()).hexdigest().upper()
            e.set("id", f"{{{digest[:8]}-{digest[8:12]}-4{digest[13:16]}-A{digest[17:20]}-{digest[20:32]}}}")
            slides = etree.SubElement(e, f"{{{P14}}}sldIdLst")
            for i in ids:
                etree.SubElement(slides, f"{{{P14}}}sldId", id=i)
        self.changed[self.base.main] = written(document)
        if "docProps/app.xml" in self.base.names:  # lleva los títulos y la cuenta de diapositivas, que ya no son esas
            data = self.base.zf.read("docProps/app.xml").decode("utf-8", "replace")
            data = re.sub(r"<(HeadingPairs|TitlesOfParts|Words|Paragraphs|Notes|HiddenSlides)>.*?</\1>", "", data, flags=re.S)
            self.changed["docProps/app.xml"] = re.sub(r"<Slides>\d*</Slides>", f"<Slides>{len(self.slide_list)}</Slides>", data).encode()


NOTES = {"es": "La primera presentación manda en el tamaño: las diapositivas de {names} se han ajustado sin deformarlas.",
         "en": "The first presentation sets the size: the slides of {names} have been fitted without distorting them."}


def run(ctx: ToolContext) -> list[dict]:
    from tools.utils.datos import listed

    paths = to_merge(ctx, lambda inp, n: modern(ctx, inp, n, "pptx"), 0.6, MAX_XML)
    decks = [Deck(path, inp.name) for path, inp in zip(paths, ctx.inputs, strict=True)]
    merger = Decks(decks[0], ctx.options)
    merger.merge(decks[1:], lambda k: ctx.report(0.6 + 0.3 * k / len(decks), None))
    name = "presentaciones-unidas.pptx" if ctx.locale != "en" else "merged-presentations.pptx"
    dst = ctx.output(name)
    merger.save(dst)
    for deck in decks:
        deck.zf.close()
    fitted = [Path(d.name).stem for d in decks[1:] if Fit.needed(d.size, decks[0].size)]
    note = NOTES.get(ctx.locale, NOTES["es"]).format(names=listed(fitted, ctx.locale)) if fitted else None
    return [{"path": str(dst), "name": name, "note": note}]
