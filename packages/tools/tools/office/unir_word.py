"""unir-word (D-476): varios documentos de Word en uno, cada uno con su aspecto.

Pegar un documento detrás de otro en Word cambia letras, márgenes y numeraciones, porque los dos usan los mismos nombres para
cosas distintas («Normal», la lista 1, el encabezado). Aquí cada documento entra como una sección propia y todo lo que choca se
renombra: estilos, listas, notas, comentarios, marcadores, imágenes y encabezados. Lo que es idéntico se comparte.

Los DOC, ODT y RTF pasan antes por LibreOffice (`antiguos.to_docx`); un DOCX se lee tal cual y no pierde nada por el camino.
"""
from __future__ import annotations

import copy
import hashlib
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from lxml import etree

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip
from tools.base import ToolContext
from tools.office.antiguos import to_docx
from tools.office.opc import MC, Bundle, Package, R, Rel, Theme, parse, theme_of, untheme_drawing, written

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WML = "application/vnd.openxmlformats-officedocument.wordprocessingml"
DOC_PR = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}docPr"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"

# Todo el texto de los documentos a la vez en memoria: lxml ocupa unas diez veces lo que el XML.
MAX_XML = 60 * 1024 * 1024
# De los demás documentos no se copia lo que es del documento entero, que lo pone el primero.
SHARED = {"styles", "numbering", "settings", "webSettings", "fontTable", "theme", "footnotes", "endnotes", "comments", "commentsExtended",
          "commentsIds", "commentsExtensible", "people", "customXml", "glossaryDocument", "vbaProject", "stylesWithEffects", "attachedTemplate"}
NOTES = {"footnotes": "footnote", "endnotes": "endnote", "comments": "comment"}
KINDS = [(part, when) for part in ("header", "footer") for when in ("default", "first", "even")]
# El orden de los hijos de `sectPr` que se tocan (ECMA-376, 17.6.17).
SECTION_ORDER = ["headerReference", "footerReference", "footnotePr", "endnotePr", "type", "pgSz", "pgMar", "paperSrc", "pgBorders", "lnNumType",
                 "pgNumType", "cols", "formProt", "vAlign", "noEndnote", "titlePg", "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings",
                 "sectPrChange"]
# Señales para cortar el texto de un documento por donde empieza y acaba lo que se junta.
START, END = "conversor-empieza", "conversor-acaba"
MARK_START, MARK_END = etree.tostring(etree.PI(START)), etree.tostring(etree.PI(END))
COSMETIC = {"rsid", "uiPriority", "semiHidden", "unhideWhenUsed", "qFormat", "locked", "aliases", "autoRedefine", "personal"}


@cache  # se llama varias veces por nodo
def q(name: str) -> str:
    return f"{{{W}}}{name}"


def rel(name: str) -> str:
    return f"{{{R}}}{name}"


def _val(node, path: str) -> str | None:
    found = node.find("/".join(q(p) for p in path.split("/"))) if node is not None else None
    return None if found is None else found.get(q("val"), "")


def _unthemed(root, own: Theme, base: Theme) -> None:
    """Letras y colores del tema escritos con su nombre: el documento unido solo tiene un tema, el del primero."""
    fonts, colors = own.fonts != base.fonts, own.colors != base.colors
    if not fonts and not colors:
        return
    untheme_drawing(root, own, base)
    for e in root.iter(etree.Element):
        if e.tag == q("rFonts") and fonts:
            for slot in ("ascii", "hAnsi", "eastAsia", "cs"):
                theme = e.attrib.pop(q("cstheme" if slot == "cs" else f"{slot}Theme"), None)
                if theme and own.fonts.get(theme):
                    e.set(q(slot), own.fonts[theme])
        elif colors:
            # Junto al color del tema, Word escribe siempre el que se ve.
            for name in [n for n in e.attrib if n.startswith(f"{{{W}}}theme")]:
                del e.attrib[name]


@dataclass
class Maps:
    """Cómo se llama en el documento unido cada cosa del que entra."""
    rels: dict[str, str] = field(default_factory=dict)
    styles: dict[str, str] = field(default_factory=dict)
    lists: dict[str, str] = field(default_factory=dict)
    notes: dict[str, dict[str, str]] = field(default_factory=lambda: {k: {} for k in NOTES.values()})
    bookmarks: dict[str, str] = field(default_factory=dict)
    paragraph: str | None = None  # el estilo de los párrafos que no dicen ninguno, si no es el del primer documento
    table: str | None = None


def _canon(e) -> bytes:
    e = copy.deepcopy(e)
    for child in [c for c in e if isinstance(c.tag, str) and etree.QName(c).localname in COSMETIC | {"name", "basedOn", "next", "link"}]:
        e.remove(child)
    for node in e.iter(etree.Element):
        for name in [n for n in node.attrib if "rsid" in n or n == q("styleId") or n == q("customStyle")]:
            del node.attrib[name]
        node.tail = None
        if node.text and not node.text.strip():
            node.text = None
    return etree.tostring(e, method="c14n", exclusive=True)


def _default(styles: dict, kind: str) -> str | None:
    """El estilo de lo que no dice ninguno: el marcado como tal o, si no hay, el que se llama como el de Word."""
    same = [(i, s) for i, s in styles.items() if s.get(q("type")) == kind]
    return next((i for i, s in same if s.get(q("default")) in ("1", "true", "on")),
                next((i for i, s in same if (_val(s, "name") or "").lower() == DEFAULT_NAMES[kind].lower()), None))


def _default_style(kind: str, styles: dict) -> tuple[str, object]:
    """Un estilo por defecto que no dice nada. Un documento puede no tenerlo, y entonces tomaría el de otro."""
    i = DEFAULT_NAMES[kind].replace(" ", "")
    while i in styles:
        i += "0"
    style = etree.Element(q("style"))
    for key, value in (("type", kind), ("default", "1"), ("styleId", i)):
        style.set(q(key), value)
    etree.SubElement(style, q("name")).set(q("val"), DEFAULT_NAMES[kind])
    return i, style


def _whole(e) -> bytes:
    return _canon(e) if e is not None else b""


def _look(styles: dict, i: str, defaults) -> tuple | None:
    """Todo lo que decide cómo se ve un estilo, con los que hereda; None si no se puede comparar con el de otro documento, porque
    lleva una lista, que se define en otra parte."""
    chain, seen = [_whole(defaults)], set()
    while i and i in styles and i not in seen:
        seen.add(i)
        if styles[i].find(f".//{q('numId')}") is not None:
            return None
        chain.append(_canon(styles[i]))
        i = _val(styles[i], "basedOn")
    return tuple(chain)


# Lo que vale cada propiedad cuando el documento no dice nada (ECMA-376, 17.3): hace falta escribirlo si el primero sí lo dice.
UNSAID = {
    "rPr": {"rFonts": {n: "Times New Roman" for n in ("ascii", "hAnsi", "eastAsia", "cs")}, "sz": {"val": "20"}, "szCs": {"val": "20"},
            "kern": {"val": "0"}, "spacing": {"val": "0"}, "color": {"val": "auto"}, "u": {"val": "none"}, "w": {"val": "100"}, "position": {"val": "0"}},
    "pPr": {"spacing": {"before": "0", "after": "0", "line": "240", "lineRule": "auto", "beforeAutospacing": "0", "afterAutospacing": "0"},
            "ind": {"left": "0", "right": "0", "firstLine": "0"}, "jc": {"val": "left"}, "widowControl": {"val": "1"}},
}
DEFAULT_NAMES = {"paragraph": "Normal", "table": "Normal Table"}
SWITCHES = {"b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "keepNext", "keepLines", "contextualSpacing", "suppressAutoHyphens", "bidi", "rtl"}
Defaults = dict[str, dict[str, dict[str, str]]]


def _defaults(styles) -> Defaults:
    """Los valores por defecto del documento, propiedad a propiedad, con los de la norma donde no dice nada."""
    found: Defaults = {}
    for name, unsaid in UNSAID.items():
        props = {tag: dict(values) for tag, values in unsaid.items() if tag in ("rFonts", "sz", "szCs", "spacing") and (name, tag) != ("rPr", "spacing")}
        own = styles.find(f"{q('docDefaults')}/{q(f'{name}Default')}/{q(name)}") if styles is not None else None
        for e in own if own is not None else ():
            if isinstance(e.tag, str) and e.tag.startswith(f"{{{W}}}"):
                values = props.setdefault(etree.QName(e).localname, {})
                for key, value in e.attrib.items():
                    key = etree.QName(key).localname
                    # La letra del tema y la escrita son la misma propiedad: vale la última que se dice.
                    values.pop({"cstheme": "cs"}.get(key, key.removesuffix("Theme")), None) if key.lower().endswith("theme") else None
                    values[key] = value
        found[name] = props
    return found


def _changes(own: Defaults, base: Defaults) -> Defaults:
    """Lo que hay que escribir en los estilos de un documento para que se vea igual con los valores por defecto de otro."""
    out: Defaults = {}
    for name in UNSAID:
        out[name] = {}
        for tag in {**own[name], **base[name]}:
            mine, theirs = own[name].get(tag), base[name].get(tag, {})
            if mine is None:
                mine = {"val": "0"} if tag in SWITCHES else UNSAID[name].get(tag)
                if mine is None:
                    continue
            if changed := {k: v for k, v in mine.items() if theirs.get(k) != v}:
                out[name][tag] = changed
    return out


# El orden que pide la norma dentro de `rPr` y `pPr` (17.3.2.28 y 17.3.1.26): Word da por roto un estilo desordenado.
RPR = ("rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid vanish webHidden color spacing w kern "
       "position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs em lang eastAsianLayout specVanish oMath").split()
PPR = ("pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd tabs suppressAutoHyphens kinsoku wordWrap "
       "overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc "
       "textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange").split()


def _sorted(e, order: list[str]) -> None:
    rank = {q(n): i for i, n in enumerate(order)}
    e[:] = sorted(e, key=lambda c: rank.get(c.tag, len(rank)))


class Document(Package):
    touched = ("styles", "numbering", "settings", "theme", "fontTable", "header", "footer", *NOTES)

    def opened(self) -> None:
        self.body = self.document.find(q("body"))
        if self.body is None:
            raise ValueError("sin cuerpo")
        self.theme = theme_of(self)

    def styles(self):
        """Los estilos, todos con su tipo y su identificador: son optativos, y los informes de SQL Server los dejan sin poner."""
        root = self.root("styles")
        for s in root.iter(q("style")) if root is not None else ():
            if s.get(q("type")) is None:
                s.set(q("type"), "paragraph")
            if s.get(q("styleId")) is None:
                s.set(q("styleId"), _val(s, "name") or "")
        return root


class Merger(Bundle):
    def __init__(self, first: Document, options):
        super().__init__(first)
        self.o = options
        self.theme = first.theme
        self.derived: set[str] = set()  # variantes de estilos del primero, cuya lista ya tiene su número definitivo
        self.lists: tuple[set[str], set[str]] = (set(), set())
        self.shared: dict[str, tuple[str, object]] = {}
        self.heads: dict[str, tuple[dict, dict]] = {}
        self._announce(first.main, first.document)
        for kind in ("styles", "numbering", "settings", "fontTable", *NOTES):
            if found := first.part(kind):
                if kind == "styles":
                    found = (found[0], first.styles())
                self.shared[kind] = found
                self.rels[found[0]] = first.relations(found[0])
                self._announce(*found)
        self.bookmarks = {e.get(q("name")) for e in first.document.iter(q("bookmarkStart"))}
        self.bookmark_id = self.drawing_id = 0
        self.known: dict[tuple, list[tuple[tuple | None, str]]] = {}  # estilos ya puestos, por su nombre de origen y su aspecto
        if "styles" in self.shared:
            root = self.shared["styles"][1]
            own = {s.get(q("styleId"), ""): s for s in root.iter(q("style"))}
            for i, s in own.items():
                look = _look(own, i, root.find(q("docDefaults")))
                self.known.setdefault((s.get(q("type")), (_val(s, "name") or "").lower()), []).append((look, i))
        self.sections: list[tuple[Document, list]] = []
        self.blank: dict[str, str] = {}
        self._own_numbers(first, first.document)
        self._start_first()

    def edited(self, pkg: Document, part: str, kind: str) -> bytes | None:
        """Los gráficos y dibujos con los colores de su tema escritos, si no es el del primero."""
        if pkg.theme == self.theme or not kind.endswith("+xml") or ("drawingml" not in kind and "ms-office" not in kind):
            return None
        root = parse(pkg.zf.read(part))
        _unthemed(root, pkg.theme, self.theme)
        return written(root)

    # --- Lo que comparten todos ---

    def _shared(self, kind: str, pkg: Document):
        """La parte del documento unido donde se añade; si el primero no la tenía, se crea vacía."""
        if kind not in self.shared:
            folder = posixpath.dirname(self.base.main)
            part = posixpath.join(folder, f"{kind}.xml")
            while part.lower() in self.used_names:
                part = posixpath.join(folder, f"u_{posixpath.basename(part)}")
            self.used_names.add(part.lower())
            source = pkg.root(kind)
            root = etree.Element(source.tag, nsmap=source.nsmap) if source is not None else etree.Element(q(kind), nsmap={"w": W})
            self.shared[kind] = (part, root)
            self.types[part] = f"{WML}.{kind}+xml"
            self.add_rel(self.base.main, Rel(kind, f"{R}/{kind}", part, False))
            self.rels[part] = {}
            if kind in ("footnotes", "endnotes"):  # las rayas que separan las notas del texto, y los ajustes que las nombran
                settings = self.shared.get("settings")
                own = [e for e in source if e.get(q("type"))]
                root.extend(copy.deepcopy(own))
                pr = q("footnotePr" if kind == "footnotes" else "endnotePr")
                if settings and settings[1].find(pr) is None:
                    node = etree.Element(pr)
                    for e in own:
                        etree.SubElement(node, q(NOTES[kind])).set(q("id"), e.get(q("id"), "0"))
                    before = [q(n) for n in ("compat", "docVars", "rsids", "themeFontLang", "clrSchemeMapping", "shapeDefaults", "decimalSymbol", "listSeparator")]
                    if kind == "footnotes":
                        before.insert(0, q("endnotePr"))
                    at = next((i for i, e in enumerate(settings[1]) if e.tag in before or not str(e.tag).startswith(f"{{{W}}}")), len(settings[1]))
                    settings[1].insert(at, node)
        part, root = self.shared[kind]
        if (source := pkg.root(kind)) is not None:
            self._announce(part, source)
        self.heads.setdefault(part, ({"w": W}, {}))
        return part, root

    def _announce(self, part: str, root) -> None:
        """Los prefijos que usa una raíz: `mc:Ignorable` los nombra por su letra, así que tienen que estar en la del documento unido."""
        names, ignorable = self.heads.setdefault(part, ({}, {}))
        for prefix, uri in root.nsmap.items():
            names.setdefault(prefix, uri)
        ignorable.update(dict.fromkeys((root.get(f"{{{MC}}}Ignorable") or "").split()))

    def _written(self, part: str, root, body=None, others: tuple = ()) -> bytes:
        """`root` como texto, con los prefijos de todos y lo de `others` al final de `body`.

        Se juntan los textos ya escritos y no los árboles: lxml, al pasar un nodo de un árbol a otro, repasa sus espacios de
        nombres, y con un documento que los declara en cada párrafo tardaba minutos.
        """
        names, ignorable = self.heads[part]
        if ignorable:
            names.setdefault("mc", MC)
        head = etree.Element(root.tag, attrib=dict(root.attrib), nsmap=names)
        if wanted := [p for p in ignorable if p in names]:
            head.set(f"{{{MC}}}Ignorable", " ".join(wanted))
        head.append(etree.PI(START))
        root.insert(0, etree.PI(START))
        if body is not None:
            body.append(etree.PI(END))
        pieces = [written(head).partition(MARK_START)[0]]
        rest = written(root).partition(MARK_START)[2]
        if body is None:
            return b"".join([*pieces, rest])
        before, _, after = rest.partition(MARK_END)
        pieces.append(before)
        for other in others:
            if any(names.get(p) != u or body.nsmap.get(p, u) != u for p, u in other.nsmap.items()):
                pieces += [etree.tostring(e, encoding="UTF-8") for e in other]  # la misma letra para otra cosa: cada trozo lleva las suyas
                continue
            other.insert(0, etree.PI(START))
            other.append(etree.PI(END))
            pieces.append(etree.tostring(other, encoding="UTF-8").partition(MARK_START)[2].partition(MARK_END)[0])
        return b"".join([*pieces, after])

    # --- Estilos ---

    def _styles(self, pkg: Document, k: int, m: Maps, theme: Theme, trees: list) -> None:
        found = pkg.styles()
        if found is None:
            found = etree.Element(q("styles"), nsmap={"w": W})
        part, base = self._shared("styles", pkg)
        _unthemed(found, theme, self.theme)
        own = {s.get(q("styleId"), ""): s for s in found.iter(q("style"))}
        ours = {s.get(q("styleId"), ""): s for s in base.iter(q("style"))}
        for kind in ("paragraph", "table"):
            if _default(ours, kind) is None:
                i, style = _default_style(kind, ours)
                ours[i] = style
                base.append(style)
        by_name = {(s.get(q("type")), (_val(s, "name") or "").lower()): i for i, s in ours.items()}
        defaults = found.find(q("docDefaults"))
        # Los del primero, con los nombres de su tema si el otro ya no los usa.
        ours_named = copy.deepcopy(base.find(q("docDefaults")))
        if ours_named is not None:
            _unthemed(ours_named, self.theme, theme)
        wrapped = etree.Element(q("styles"))
        if ours_named is not None:
            wrapped.append(ours_named)
        changes = _changes(_defaults(found), _defaults(wrapped))

        for kind in ("paragraph", "table"):
            if _default(own, kind) is None:
                i, own_default = _default_style(kind, own)
                own[i] = own_default
        normal = _default(own, "paragraph")
        wanted = self._needed(pkg, own, {normal, _default(own, "table")} - {None}, trees)
        fresh, taken = [], set(by_name)
        for i in own:  # en el orden del documento
            if i not in wanted:
                continue
            s = own[i]
            name = (s.get(q("type")), (_val(s, "name") or "").lower())
            twin = by_name.get(name)
            if twin and self.o.estilos == "primero":
                m.styles[i] = self._restarted(ours, twin, k) or twin
                continue
            look = _look(own, i, defaults)
            same = next((known for its, known in self.known.get(name, ()) if look and its == look), None)
            if same:
                m.styles[i] = same
                continue
            new = i if i not in ours and not twin else f"{i[:200]}d{k}"
            while new in ours or new in m.styles.values():
                new += "x"
            m.styles[i] = new
            fresh.append((i, new, bool(twin)))
            self.known.setdefault(name, []).append((look, new))
        for i, new, renamed in fresh:
            s = copy.deepcopy(own[i])
            s.set(q("styleId"), new)
            s.attrib.pop(q("default"), None)
            if renamed:
                s.set(q("customStyle"), "1")
                name = f"{_val(s, 'name')} ({k})"
                while (s.get(q("type")), name.lower()) in taken:
                    name += "*"
                taken.add((s.get(q("type")), name.lower()))
                s.find(q("name")).set(q("val"), name)
                for alias in s.findall(q("aliases")):
                    s.remove(alias)
            for tag in ("basedOn", "next", "link"):
                e = s.find(q(tag))
                if e is not None:
                    if e.get(q("val")) in m.styles:
                        e.set(q("val"), m.styles[e.get(q("val"))])
                    else:
                        s.remove(e)
            # Lo que ponía el documento por defecto va ahora en los estilos de los que cuelgan los demás.
            if self.o.estilos != "primero" and s.get(q("type")) == "paragraph" and s.find(q("basedOn")) is None:
                self._bake(s, changes)
            base.append(s)
        if self.o.estilos != "primero":
            for tree in trees:
                self._table_spacing(tree, own, normal, _default(own, "table"), changes)
        m.paragraph = m.styles.get(normal) if normal and m.styles.get(normal) != _default(ours, "paragraph") else None
        table = _default(own, "table")
        m.table = m.styles.get(table) if table and m.styles.get(table) != _default(ours, "table") else None

    def _needed(self, pkg: Document, own: dict, start: set[str], trees: list) -> set[str]:
        """Los estilos que usa el texto y los que les hacen falta; de paso, las listas (`self.lists`), que también se nombran entre ellas."""
        numbering = pkg.root("numbering")
        nums = {e.get(q("numId")): e for e in numbering.findall(q("num"))} if numbering is not None else {}
        abstracts = {e.get(q("abstractNumId")): e for e in numbering.findall(q("abstractNum"))} if numbering is not None else {}
        by_link = {_val(e, "styleLink"): i for i, e in abstracts.items()}
        styles, lists, kinds = set(), set(), set()
        pending = [("style", i) for i in start]
        for tree in trees:
            for e in tree.iter(q("pStyle"), q("rStyle"), q("tblStyle"), q("numId")):
                pending.append(("list" if e.tag == q("numId") else "style", e.get(q("val"), "")))
        while pending:
            what, i = pending.pop()
            if what == "style" and i in own and i not in styles:
                styles.add(i)
                pending += [("style", v) for v in (_val(own[i], n) for n in ("basedOn", "link")) if v]
                pending += [("list", e.get(q("val"), "")) for e in own[i].iter(q("numId"))]
            elif what == "list" and i in nums and i not in lists:
                lists.add(i)
                pending.append(("kind", _val(nums[i], "abstractNumId") or ""))
            elif what == "kind" and i in abstracts and i not in kinds:
                kinds.add(i)
                if link := _val(abstracts[i], "numStyleLink"):
                    pending += [("style", link), ("kind", by_link.get(link, ""))]
                elif link := _val(abstracts[i], "styleLink"):
                    pending.append(("style", link))
        self.lists = lists, kinds
        return styles

    def _restarted(self, ours: dict, twin: str, k: int) -> str | None:
        """Con el aspecto del primero, una lista numerada por su estilo («Lista con números») seguiría la cuenta del documento de
        antes. Se hace una variante del estilo que empieza de nuevo; los títulos numerados sí siguen: son los capítulos."""
        chain, i = [], twin
        while i in ours and i not in chain:
            chain.append(i)
            i = _val(ours[i], "basedOn")
        lists = [(ours[i], n) for i in chain if (n := _val(ours[i], "pPr/numPr/numId"))]
        if not lists or "numbering" not in self.shared or any(ours[i].find(f"{q('pPr')}/{q('outlineLvl')}") is not None for i in chain):
            return None
        root = self.shared["numbering"][1]
        style, number = lists[0]
        num = next((e for e in root.findall(q("num")) if e.get(q("numId")) == number), None)
        abstract = next((e for e in root.findall(q("abstractNum")) if num is not None and e.get(q("abstractNumId")) == _val(num, "abstractNumId")), None)
        if abstract is None:
            return None
        levels = abstract.findall(q("lvl"))
        level = _val(style, "pPr/numPr/ilvl") or next((e.get(q("ilvl")) for e in levels if _val(e, "pStyle") == style.get(q("styleId"))), "0")
        if all(_val(e, "numFmt") in ("bullet", "none") for e in levels if e.get(q("ilvl")) == level):
            return None
        new_num = copy.deepcopy(num)
        new_id = str(max(int(e.get(q("numId"))) for e in root.findall(q("num"))) + 1)
        new_num.set(q("numId"), new_id)
        for e in new_num.findall(q("lvlOverride")):
            new_num.remove(e)
        for e in levels:
            over = etree.SubElement(new_num, q("lvlOverride"))
            over.set(q("ilvl"), e.get(q("ilvl"), "0"))
            etree.SubElement(over, q("startOverride")).set(q("val"), _val(e, "start") or "1")
        root.insert(next((i for i, e in enumerate(root) if e.tag == q("numIdMacAtCleanup")), len(root)), new_num)
        new = f"{twin[:200]}d{k}"
        while new in ours:
            new += "x"
        derived = etree.Element(q("style"))
        for name, value in (("type", "paragraph"), ("customStyle", "1"), ("styleId", new)):
            derived.set(q(name), value)
        for name, value in (("name", f"{_val(ours[twin], 'name')} ({k})"), ("basedOn", twin)):
            etree.SubElement(derived, q(name)).set(q("val"), value)
        ppr = etree.SubElement(derived, q("pPr"))
        numpr = etree.SubElement(ppr, q("numPr"))
        etree.SubElement(numpr, q("ilvl")).set(q("val"), level)
        etree.SubElement(numpr, q("numId")).set(q("val"), new_id)
        for tag in ("tabs", "ind"):  # con lista propia, la sangría de la lista taparía la del estilo
            if (e := next((e for i in chain if (e := ours[i].find(f"{q('pPr')}/{q(tag)}")) is not None), None)) is not None:
                ppr.append(copy.deepcopy(e))
        self.shared["styles"][1].append(derived)
        ours[new] = derived
        self.derived.add(new)
        return new

    @staticmethod
    def _bake(style, changes: Defaults) -> None:
        """Escribe en un estilo lo que ponía su documento por defecto, sin tapar lo que dice el estilo."""
        for name, order in (("pPr", PPR), ("rPr", RPR)):
            if not changes[name]:
                continue
            props = style.find(q(name))
            if props is None:
                props = etree.Element(q(name))
                after = [q(n) for n in ("rPr", "tblPr", "trPr", "tcPr", "tblStylePr")][0 if name == "pPr" else 1:]
                style.insert(next((i for i, e in enumerate(style) if e.tag in after), len(style)), props)
            for tag, values in changes[name].items():
                e = props.find(q(tag))
                if e is None:
                    e = etree.SubElement(props, q(tag))
                elif tag not in ("rFonts", "spacing", "lang", "ind"):
                    continue  # el estilo ya dice la suya
                for key, value in values.items():
                    twin = {"cs": "cstheme", "cstheme": "cs"}.get(key) or (key.removesuffix("Theme") if key.endswith("Theme") else f"{key}Theme")
                    if e.get(q(key)) is None and (tag != "rFonts" or e.get(q(twin)) is None):
                        e.set(q(key), value)
            _sorted(props, order)

    @staticmethod
    def _table_spacing(root, own: dict, normal: str | None, table: str | None, changes: Defaults) -> None:
        """El interlineado de una tabla manda sobre el del documento, pero no sobre el de un estilo de párrafo: al pasar aquel a los
        estilos, taparía el de la tabla. Donde pasa eso, se escribe en el párrafo."""
        moved = changes["pPr"].get("spacing", {})
        if not moved:
            return

        def said(i: str | None) -> dict[str, str]:
            chain, seen = [], set()
            while i and i in own and i not in seen:
                seen.add(i)
                chain.append(own[i].find(f"{q('pPr')}/{q('spacing')}"))
                i = _val(own[i], "basedOn")
            return {k: v for e in reversed(chain) if e is not None for k, v in e.attrib.items()}

        styles: dict[str | None, dict[str, str]] = {}
        for tbl in root.iter(q("tbl")):
            i = _val(tbl, "tblPr/tblStyle") or table
            if i not in styles:
                styles[i] = {k: v for k, v in said(i).items() if etree.QName(k).localname in moved}
            for p in tbl.iterfind(f"{q('tr')}/{q('tc')}/{q('p')}") if styles[i] else ():
                j = _val(p, "pPr/pStyle") or normal
                if j not in styles:
                    styles[j] = said(j)
                direct = p.find(f"{q('pPr')}/{q('spacing')}")
                missing = {k: v for k, v in styles[i].items() if k not in styles[j] and (direct is None or k not in direct.attrib)}
                if not missing:
                    continue
                if direct is None:
                    ppr = p.find(q("pPr"))
                    if ppr is None:
                        ppr = etree.Element(q("pPr"))
                        p.insert(0, ppr)
                    direct = etree.SubElement(ppr, q("spacing"))
                    _sorted(ppr, PPR)
                direct.attrib.update(missing)

    # --- Listas ---

    def _numbering(self, pkg: Document, k: int, m: Maps, done: dict[str, str], theme: Theme) -> None:
        found = pkg.part("numbering")
        if not found:
            return
        source, own = found
        part, base = self._shared("numbering", pkg)
        _unthemed(own, theme, self.theme)

        def top(tag: str, name: str) -> int:
            return max((int(e.get(q(name))) for e in base.iter(q(tag)) if (e.get(q(name)) or "").isdigit()), default=0)

        rids = self._relink(pkg, source, part, k, done)
        bullets, abstracts = {}, {}
        next_bullet, next_abstract, next_num = top("numPicBullet", "numPicBulletId"), top("abstractNum", "abstractNumId"), top("num", "numId")
        for e in own.findall(q("numPicBullet")):
            next_bullet += 1
            bullets[e.get(q("numPicBulletId"), "")] = str(next_bullet)
            e.set(q("numPicBulletId"), str(next_bullet))
            self._rids(e, rids)
            at = next((i for i, x in enumerate(base) if x.tag != q("numPicBullet")), len(base))
            base.insert(at, e)
        lists, kinds = self.lists
        for e in own.findall(q("abstractNum")):
            if e.get(q("abstractNumId")) not in kinds:
                continue
            next_abstract += 1
            abstracts[e.get(q("abstractNumId"), "")] = str(next_abstract)
            e.set(q("abstractNumId"), str(next_abstract))
            # Con la misma marca, Word toma dos listas por una y sigue contando donde lo dejó la otra.
            nsid = e.find(q("nsid"))
            if nsid is not None:
                nsid.set(q("val"), hashlib.sha256(f"{k}:{nsid.get(q('val'))}".encode()).hexdigest()[:8].upper())
            for link in list(e.iter(q("pStyle"), q("styleLink"), q("numStyleLink"))):
                name = m.styles.get(link.get(q("val"), ""))
                if name is None or name in self._before:  # un estilo que no ha venido, o que es el del primero y ya tiene su lista
                    link.getparent().remove(link)
                else:
                    link.set(q("val"), name)
            for b in e.iter(q("lvlPicBulletId")):
                b.set(q("val"), bullets.get(b.get(q("val"), ""), b.get(q("val"), "")))
            at = next((i for i, x in enumerate(base) if x.tag in (q("num"), q("numIdMacAtCleanup"))), len(base))
            base.insert(at, e)
        for e in own.findall(q("num")):
            if e.get(q("numId")) not in lists:
                continue
            next_num += 1
            m.lists[e.get(q("numId"), "")] = str(next_num)
            e.set(q("numId"), str(next_num))
            link = e.find(q("abstractNumId"))
            if link is not None:
                link.set(q("val"), abstracts.get(link.get(q("val"), ""), "0"))
            at = next((i for i, x in enumerate(base) if x.tag == q("numIdMacAtCleanup")), len(base))
            base.insert(at, e)

    # --- Letras ---

    def _fonts(self, pkg: Document, k: int, done: dict[str, str]) -> None:
        """Lo que dice el documento de cada letra: con qué cambiarla si falta y, a veces, la propia letra incrustada."""
        found = pkg.part("fontTable")
        if not found:
            return
        part, base = self._shared("fontTable", pkg)
        known = {(e.get(q("name")) or "").lower(): e for e in base.iter(q("font"))}
        fresh = [e for e in found[1].iter(q("font")) if (e.get(q("name")) or "").lower() not in known]
        rids = self._relink(pkg, found[0], part, k, done)
        for e in fresh:
            self._rids(e, rids)
            base.append(e)

    # --- Notas y comentarios ---

    def _note_ids(self, pkg: Document, m: Maps) -> dict[str, tuple[str, object]]:
        """Números nuevos para las notas y los comentarios; el texto se añade al final, cuando ya se saben todos."""
        found = {}
        for kind, tag in NOTES.items():
            part = pkg.part(kind)
            if not part:
                continue
            own = [e for e in part[1].findall(q(tag)) if e.get(q("type")) in (None, "normal")]
            if not own:
                continue
            _, base = self._shared(kind, pkg)
            top = max((int(e.get(q("id"))) for e in base.findall(q(tag)) if re.fullmatch(r"\d+", e.get(q("id")) or "")), default=0)
            for n, e in enumerate(own, top + 1):
                m.notes[tag][e.get(q("id"), "")] = str(n)
            found[kind] = (part[0], own)
        return found

    def _add_notes(self, pkg: Document, k: int, m: Maps, notes: dict, done: dict[str, str]) -> None:
        for kind, (source, own) in notes.items():
            part, base = self.shared[kind]
            rids = self._relink(pkg, source, part, k, done)
            for e in own:
                e.set(q("id"), m.notes[NOTES[kind]][e.get(q("id"), "")])
                self._adapt(e, m, rids)
                base.append(e)

    # --- El texto ---

    def _relink(self, pkg: Document, source: str, owner: str, k: int, done: dict[str, str]) -> dict[str, str]:
        """Copia lo que usa una parte (imágenes, gráficos, enlaces) y devuelve sus nombres nuevos."""
        rids = {}
        for rid, r in pkg.relations(source).items():
            if r.kind in SHARED or (not r.outside and r.target not in pkg.names):
                continue
            target = r.target if r.outside else done.get(r.target) or self.copy(pkg, r.target, k, done)
            rids[rid] = self.add_rel(owner, Rel(r.kind, r.type, target, r.external))
        return rids

    @staticmethod
    def _rids(root, rids: dict[str, str]) -> None:
        for e in root.iter(etree.Element):
            for name, value in e.attrib.items():
                if name.startswith(f"{{{R}}}") and value in rids:
                    e.set(name, rids[value])

    def _own_numbers(self, pkg: Document, root) -> None:
        """Los dibujos y los marcadores se numeran de corrido en todo el documento."""
        ids: dict[str, str] = {}
        for e in root.iter(DOC_PR, q("bookmarkStart"), q("bookmarkEnd")):
            if e.tag == DOC_PR:
                self.drawing_id += 1
                e.set("id", str(self.drawing_id))
                continue
            old = e.get(q("id"), "")
            if e.tag == q("bookmarkStart") or old not in ids:
                self.bookmark_id += 1
                ids[old] = str(self.bookmark_id)
            e.set(q("id"), ids[old])

    def _bookmarks(self, root, k: int, m: Maps) -> None:
        for e in root.iter(q("bookmarkStart")):
            name = e.get(q("name"), "")
            if name in self.bookmarks and name != "_GoBack":
                new = f"{name[:32]}_d{k}"
                while new in self.bookmarks:
                    new += "x"
                m.bookmarks[name] = new
                e.set(q("name"), new)
            self.bookmarks.add(e.get(q("name"), ""))

    def _adapt(self, root, m: Maps, rids: dict[str, str]) -> None:
        """Cambia en un trozo de texto todo lo que tiene otro nombre en el documento unido."""
        refs = {q("footnoteReference"): "footnote", q("endnoteReference"): "endnote", q("commentReference"): "comment",
                q("commentRangeStart"): "comment", q("commentRangeEnd"): "comment"}
        names = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, sorted(m.bookmarks, key=len, reverse=True))) + r")(?![\w.])") if m.bookmarks else None

        def renamed(text: str | None) -> str:
            return names.sub(lambda x: m.bookmarks[x[1]], text or "") if names else text or ""

        gone = []
        for e in list(root.iter(etree.Element)):  # antes de poner los estilos que faltan, que ya llevan su nombre nuevo
            tag = e.tag
            if tag in (q("pStyle"), q("rStyle"), q("tblStyle")):
                e.set(q("val"), m.styles.get(e.get(q("val"), ""), e.get(q("val"), "")))
            elif tag == q("numId"):
                e.set(q("val"), m.lists.get(e.get(q("val"), ""), e.get(q("val"), "")))
            elif tag in refs:
                e.set(q("id"), m.notes[refs[tag]].get(e.get(q("id"), ""), e.get(q("id"), "")))
            elif tag == q("hyperlink") and e.get(q("anchor")) in m.bookmarks:
                e.set(q("anchor"), m.bookmarks[e.get(q("anchor"))])
            elif tag == q("instrText"):
                e.text = renamed(e.text)
            elif tag == q("fldSimple"):
                e.set(q("instr"), renamed(e.get(q("instr"))))
            elif tag == q("sdtPr"):
                # Un control atado a los datos del documento enseñaría los del primero (el título de la portada, por ejemplo).
                gone += [c for c in e if c.tag == q("id") or (isinstance(c.tag, str) and etree.QName(c).localname == "dataBinding")]
            elif tag == q("p") and m.paragraph:
                self._put_style(e, "pPr", "pStyle", m.paragraph)
            elif tag == q("tbl") and m.table:
                self._put_style(e, "tblPr", "tblStyle", m.table)
            for name in (f"{W14}paraId", f"{W14}textId"):
                e.attrib.pop(name, None)
            for name, value in e.attrib.items():
                if name.startswith(f"{{{R}}}") and value in rids:
                    e.set(name, rids[value])
        for e in gone:
            e.getparent().remove(e)

    @staticmethod
    def _put_style(e, props: str, tag: str, value: str) -> None:
        pr = e.find(q(props))
        if pr is None:
            pr = etree.Element(q(props))
            e.insert(0, pr)
        if pr.find(q(tag)) is None:
            style = etree.Element(q(tag))
            style.set(q("val"), value)
            pr.insert(0, style)

    # --- Secciones ---

    @staticmethod
    def _section_list(body) -> list:
        last = body.find(q("sectPr"))
        if last is None:
            last = etree.SubElement(body, q("sectPr"))
        return [s for s in body.iter(q("sectPr")) if s.getparent().tag == q("pPr") or s is last]

    @staticmethod
    def _place(section, tag: str, attrs: dict[str, str]):
        e = section.find(q(tag))
        if e is None:
            e = etree.Element(q(tag))
            rank = SECTION_ORDER.index(tag)
            at = next((i for i, c in enumerate(section) if etree.QName(c).localname in SECTION_ORDER[rank + 1:]), len(section))
            section.insert(at, e)
        for name, value in attrs.items():
            e.set(q(name), value)
        return e

    def _reference(self, section, part: str, when: str):
        return next((e for e in section.findall(q(f"{part}Reference")) if (e.get(q("type")) or "default") == when), None)

    def _refer(self, section, part: str, when: str, rid: str) -> None:
        e = etree.Element(q(f"{part}Reference"))
        e.set(q("type"), when)
        e.set(rel("id"), rid)
        section.insert(0, e)

    def _start_first(self) -> None:
        self.sections.append((self.base, self._section_list(self.base.body)))

    def _blank(self, part: str) -> str:
        """Un encabezado o un pie vacío: una sección que no dice el suyo repite el del documento de antes."""
        if part not in self.blank:
            name = self.new_name(posixpath.join(posixpath.dirname(self.base.main), f"{part}Vacio.xml"), 0)
            root = etree.Element(q("hdr" if part == "header" else "ftr"), nsmap={"w": W})
            root.append(self._tiny())
            self.changed[name] = written(root)
            self.types[name] = f"{WML}.{part}+xml"
            self.blank[part] = self.add_rel(self.base.main, Rel(part, f"{R}/{part}", name, False))
        return self.blank[part]

    @staticmethod
    def _even_odd(pkg: Document) -> bool:
        settings = pkg.root("settings")
        e = settings.find(q("evenAndOddHeaders")) if settings is not None else None
        return e is not None and e.get(q("val")) not in ("0", "false", "off")

    def _finish_sections(self) -> None:
        even_odd = [self._even_odd(pkg) for pkg, _ in self.sections]
        if any(even_odd):
            for (_, sections), own in zip(self.sections, even_odd, strict=True):
                for s in sections if not own else ():
                    # Este documento no distinguía pares de impares: en las pares, lo mismo que en las demás.
                    for part in ("header", "footer"):
                        if (e := self._reference(s, part, "even")) is not None:
                            s.remove(e)
                        if (e := self._reference(s, part, "default")) is not None:
                            self._refer(s, part, "even", e.get(rel("id")))
            if not even_odd[0] and "settings" in self.shared:
                settings = self.shared["settings"][1]
                before = {q(n) for n in ("writeProtection", "view", "zoom", "removePersonalInformation", "removeDateAndTime", "doNotDisplayPageBoundaries",
                                         "displayBackgroundShape", "printPostScriptOverText", "printFractionalCharacterWidth", "printFormsData",
                                         "embedTrueTypeFonts", "embedSystemFonts", "saveSubsetFonts", "saveFormsData", "mirrorMargins",
                                         "alignBordersAndEdges", "bordersDoNotSurroundHeader", "bordersDoNotSurroundFooter", "gutterAtTop",
                                         "hideSpellingErrors", "hideGrammaticalErrors", "activeWritingStyle", "proofState", "formsDesign",
                                         "attachedTemplate", "linkStyles", "stylePaneFormatFilter", "stylePaneSortMethod", "documentType", "mailMerge",
                                         "revisionView", "trackRevisions", "doNotTrackMoves", "doNotTrackFormatting", "documentProtection",
                                         "autoFormatOverride", "styleLockTheme", "styleLockQFSet", "defaultTabStop", "autoHyphenation",
                                         "consecutiveHyphenLimit", "hyphenationZone", "doNotHyphenateCaps", "showEnvelope", "summaryLength",
                                         "clickAndTypeStyle", "defaultTableStyle")}
                for e in settings.findall(q("evenAndOddHeaders")):
                    settings.remove(e)
                at = next((i for i, e in enumerate(settings) if e.tag not in before), len(settings))
                settings.insert(at, etree.Element(q("evenAndOddHeaders")))
        seen: set[tuple[str, str]] = set()
        for n, (_, sections) in enumerate(self.sections):
            first = sections[0]
            if n:
                kind = first.find(q("type"))
                if self.o.empezar == "seguido":
                    self._place(first, "type", {"val": "continuous"})
                elif kind is None or kind.get(q("val")) not in ("oddPage", "evenPage"):
                    self._place(first, "type", {"val": "nextPage"})
                for part, when in KINDS:
                    if (part, when) in seen and self._reference(first, part, when) is None:
                        self._refer(first, part, when, self._blank(part))
                numbers = first.find(q("pgNumType"))
                if self.o.numeracion == "propia":
                    if numbers is None or numbers.get(q("start")) is None:
                        self._place(first, "pgNumType", {"start": "1"})
                elif numbers is not None:
                    numbers.attrib.pop(q("start"), None)
            seen |= {(p, w) for s in sections for p, w in KINDS if self._reference(s, p, w) is not None}

    def _total_pages(self, pkg: Document, parts: dict[str, str]) -> None:
        """«Página 2 de 5»: si cada documento cuenta las suyas, el total también es el suyo (el de su sección)."""
        if self.o.numeracion != "propia" or len(self.sections[-1][1]) != 1:
            return
        for source, new in parts.items():
            root = parse(self.changed.get(new) or pkg.zf.read(source))
            hit = False
            for e in root.iter(q("instrText"), q("fldSimple")):
                text = e.text if e.tag == q("instrText") else e.get(q("instr"))
                if text and re.search(r"\bNUMPAGES\b", text):
                    hit = True
                    text = re.sub(r"\bNUMPAGES\b", "SECTIONPAGES", text)
                    if e.tag == q("instrText"):
                        e.text = text
                    else:
                        e.set(q("instr"), text)
            if hit:
                self.changed[new] = written(root)

    # --- Montaje ---

    def add(self, pkg: Document, k: int) -> None:
        m, done, theme = Maps(), {}, pkg.theme
        headers = {r.target for r in pkg.rels.values() if r.kind in ("header", "footer") and r.target in pkg.names}
        extra = {part: parse(pkg.zf.read(part)) for part in headers}
        notes = self._note_ids(pkg, m)
        self._styles(pkg, k, m, theme, [pkg.document, *extra.values(), *(e for _, own in notes.values() for e in own)])
        self._numbering(pkg, k, m, done, theme)
        self._fonts(pkg, k, done)
        fresh = set(m.styles.values()) - self._before - self.derived
        for style in self.shared["styles"][1] if "styles" in self.shared else ():
            for e in style.iter(q("numId")) if style.get(q("styleId")) in fresh else ():
                e.set(q("val"), m.lists.get(e.get(q("val"), ""), e.get(q("val"), "")))
        self._before |= set(m.styles.values())
        rids = self._relink(pkg, pkg.main, self.base.main, k, done)
        for root in (pkg.document, *extra.values(), *(e for _, own in notes.values() for e in own)):
            self._bookmarks(root, k, m)
            self._own_numbers(pkg, root)
        _unthemed(pkg.document, theme, self.theme)
        self._adapt(pkg.document, m, rids)
        for part, root in extra.items():
            _unthemed(root, theme, self.theme)
            self._adapt(root, m, {})  # sus relaciones se copian con los mismos nombres
            self.changed[done[part]] = written(root)
        for _, own in notes.values():
            for e in own:
                _unthemed(e, theme, self.theme)
        self._add_notes(pkg, k, m, notes, done)
        self.sections.append((pkg, self._section_list(pkg.body)))
        self._total_pages(pkg, {part: done[part] for part in headers})

    def merge(self, others: list[Document]) -> None:
        first = {r.target: r.target for r in self.base.rels.values() if r.kind in ("header", "footer") and r.target in self.base.names}
        styles = self.shared.get("styles")
        self._before = {s.get(q("styleId")) for s in styles[1].iter(q("style"))} if styles else set()
        if others:
            self._total_pages(self.base, first)
        for k, pkg in enumerate(others, 2):
            self.add(pkg, k)
        self._finish_sections()
        *before, last = self.base, *others
        for pkg in before:
            self._close_section(pkg.body)
        blocks = [e for e in last.body if e.tag in (q("p"), q("tbl"), q("sdt"))]
        if not blocks or blocks[-1].tag == q("tbl"):  # un documento que acaba en tabla sin párrafo detrás pierde su página en LibreOffice
            last.body.insert(last.body.index(last.body.find(q("sectPr"))), self._tiny())
        for pkg in others:
            self._announce(self.base.main, pkg.document)
        self.changed[self.base.main] = self._written(self.base.main, self.base.document, self.base.body, tuple(p.body for p in others))
        for part, tree in self.shared.values():
            self.changed[part] = self._written(part, tree)

    @staticmethod
    def _tiny():
        """Un párrafo vacío que casi no ocupa."""
        return etree.fromstring(f'<w:p xmlns:w="{W}"><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/>'
                                '<w:rPr><w:sz w:val="2"/></w:rPr></w:pPr></w:p>')

    @staticmethod
    def _close_section(body) -> None:
        """La última sección de un documento va al final del cuerpo; al venir otro detrás, pasa a su último párrafo."""
        section = body.find(q("sectPr"))
        at = body.index(section)
        body.remove(section)
        last = next((e for e in reversed(body[:at]) if isinstance(e.tag, str) and etree.QName(e).localname not in ("bookmarkStart", "bookmarkEnd", "proofErr")), None)
        pr = last.find(q("pPr")) if last is not None and last.tag == q("p") else None
        if last is None or last.tag != q("p") or (pr is not None and pr.find(q("sectPr")) is not None):
            # Tras una tabla hace falta un párrafo: casi sin alto, para que no salte a otra página.
            last = Merger._tiny()
            body.append(last)
            pr = last.find(q("pPr"))
        if pr is None:
            pr = etree.Element(q("pPr"))
            last.insert(0, pr)
        pr.append(section)
        _sorted(pr, PPR)

def _readable(path: Path) -> bool:
    """Si es un DOCX de los normales: el «estricto» de ISO usa otras direcciones para todo y se pasa antes por LibreOffice."""
    try:
        with zipfile.ZipFile(path) as zf:
            types = zf.read("[Content_Types].xml")
            main = re.search(rb'PartName="/([^"]+)"[^>]*wordprocessingml\.document\.main\+xml', types)
            name = main[1].decode() if main else "word/document.xml"
            with zf.open(name) as data:
                return W.encode() in data.read(1 << 16)
    except (KeyError, zipfile.BadZipFile, OSError):
        return False


def run(ctx: ToolContext) -> list[dict]:
    if len(ctx.inputs) < 2:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "merge_one")
    ctx.work.mkdir(parents=True, exist_ok=True)
    paths, total = [], 0
    for n, inp in enumerate(ctx.inputs):  # antes de leer ninguno: LibreOffice y los textos no caben a la vez en la memoria
        ctx.report(0.7 * n / len(ctx.inputs), None)
        ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
        path = inp.path
        if ext == "docx":
            check_zip(path)
        if ext != "docx" or not _readable(path):
            path = to_docx(ctx, inp, n)
        with zipfile.ZipFile(path) as zf:
            total += sum(i.file_size for i in zf.infolist() if i.filename.endswith(".xml") and "/embeddings/" not in i.filename)
        if total > MAX_XML:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "merge_text")
        paths.append(path)
    ctx.report(0.7, None)
    packages = [Document(path, inp.name) for path, inp in zip(paths, ctx.inputs, strict=True)]
    merger = Merger(packages[0], ctx.options)
    merger.merge(packages[1:])
    name = "documentos-unidos.docx" if ctx.locale != "en" else "merged-documents.docx"
    dst = ctx.output(name)
    merger.save(dst)
    for pkg in packages:
        pkg.zf.close()
    return [{"path": str(dst), "name": name, "note": None}]
