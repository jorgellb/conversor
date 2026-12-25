"""dividir-excel (D-484): un libro en varios, cada hoja en el suyo o las filas de una hoja repartidas en archivos.

Como al unir (`libros_excel.py`), se copian las partes del XLSX sin pasar por ningún programa, y así queda todo como estaba: formatos,
anchos, gráficos, reglas. Lo que cambia es lo que ya no puede ser: una fórmula que usa otra hoja se queda con su resultado. Lo de las
demás hojas no viaja escondido en ningún archivo: ni sus textos, ni los datos de sus tablas dinámicas, ni sus nombres.
"""
from __future__ import annotations

import copy
import mmap
import posixpath
import re
import zipfile
from array import array
from bisect import bisect_left, bisect_right
from dataclasses import replace
from itertools import islice
from pathlib import Path
from xml.sax.saxutils import unescape

from lxml import etree
from openpyxl.utils import get_column_letter, range_boundaries

from core.errors import ErrorCode, ToolError, file_detail
from tools.base import ToolContext
from tools.office.libros_excel import ATTRS, ENTITIES, RICH, SLICERS, Book, Maps, S, Sheet, _attr, _pieces, _text_of, _without, q, rel
from tools.office.opc import A, C, Bundle, Package, R, Rel, parse, written
from tools.office.unir_excel import EXCEL_ROWS, MAX_XML, SAMPLE, STREAMED, _as_xlsx, _scan
from tools.reparto import Share, find_column, handed_over, summary

ROW = re.compile(rf"<(?P<p>(?:\w+:)?)row(?P<attrs>(?=[\s/>]){ATTRS})(?:/>|>(?P<cells>.*?)</(?P=p)row>)", re.S)
CELL = re.compile(rf"<(?P<p>(?:\w+:)?)c(?P<attrs>(?=[\s/>]){ATTRS})(?:/>|>(?P<inside>.*?)</(?P=p)c>)", re.S)
FORMULA = re.compile(rf"<(?P<p>(?:\w+:)?)f(?P<attrs>(?=[\s/>]){ATTRS})(?:/>|>(?P<text>[^<]*)</(?P=p)f>)")
VALUE = re.compile(r"<((?:\w+:)?)v(?:\s[^>]*)?>([^<]*)</\1v>")
NO_VALUE = re.compile(r"<(?:\w+:)?v(?:\s[^>]*)?(?:/>|></(?:\w+:)?v>)")
PLACED = re.compile(r"""(<(?:\w+:)?c\s(?:[^>]*?\s)?r=["'][A-Z]{1,3})\d+""")
END = re.compile(r"\s*</(?:\w+:)?sheetData\s*>")
INDIRECT = re.compile(r"\bINDIRECT\(", re.I)
CELLS = re.compile(r"\$?\b[A-Z]{1,3}\$?(\d+)\b(?!\()")
FIXED = re.compile(r"(?<![:$\w])\$?[A-Z]{1,3}\$(\d+)(?![\d:(])")  # una sola celda, siempre la misma: «$F$3»
GONE = "\0"  # el nombre que se le da a lo que se queda fuera: si aparece en una fórmula, la fórmula usa algo que no está
FAR = 50  # más abajo de esta fila no se cree que estén los títulos
ALL, NONE = 0xFFFF, 0xFFFE  # filas que van en todos los archivos, o en ninguno
# Lo que se lleva de detrás de las celdas cuando se reparten las filas: lo demás (dibujos, comentarios, enlaces) está puesto en una fila.
WHOLE_SHEET = ("sheetProtection", "autoFilter", "mergeCells", "phoneticPr", "conditionalFormatting", "dataValidations", "printOptions", "pageMargins",
               "pageSetup", "headerFooter", "tableParts")
KEPT = {"worksheet", "chartsheet", "styles", "theme", "externalLink", "person", "pivotCacheDefinition", *RICH}

NOTES = {
    "es": {"sheets": "{n} hojas, cada una en su archivo.", "hidden": "Las hojas ocultas no se han incluido: {names}.",
           "empty": "Las hojas vacías no se han incluido: {names}.", "values": "{n} fórmula(s) que usaban otras hojas llevan su resultado.",
           "lists": "{n} lista(s) desplegable(s) que salían de otras celdas no se han incluido.", "open": "Se ha dividido la hoja «{name}», que era la que estaba abierta.",
           "rows": "Las fórmulas llevan su resultado.", "drawings": "Las imágenes, los gráficos y los comentarios de la hoja no se han incluido.",
           "filter": "La hoja tenía un filtro puesto: están también las filas que ocultaba.",
           "formulas": "{n} fórmula(s) sin su resultado guardado salen vacías: abre el libro en Excel, guárdalo y vuelve a dividirlo."},
    "en": {"sheets": "{n} sheets, each in its own file.", "hidden": "Hidden sheets have not been included: {names}.",
           "empty": "Empty sheets have not been included: {names}.", "values": "{n} formula(s) that used other sheets carry their result.",
           "lists": "{n} drop-down list(s) that came from other cells have not been included.", "open": "The “{name}” sheet, the one that was open, has been split.",
           "rows": "Formulas carry their result.", "drawings": "The pictures, charts and comments on the sheet have not been included.",
           "filter": "The sheet had a filter on: the rows it was hiding are there too.",
           "formulas": "{n} formula(s) without a saved result come out empty: open the workbook in Excel, save it and split it again."},
}


class Texts:
    """Los textos compartidos, en un archivo y con el sitio de cada uno: en un libro grande no caben en memoria, y cada libro nuevo
    lleva los suyos escritos en su celda."""

    def __init__(self, book: Book, path: Path):
        self.at = array("Q", [0])
        part = next((r.target for r in book.rels.values() if r.kind == "sharedStrings" and r.target in book.names), None)
        own = f' xmlns="{S}"'.encode()
        with path.open("wb") as out:
            if part is not None:
                try:
                    with book.zf.open(part) as data:
                        for _, e in etree.iterparse(data, tag=q("si"), resolve_entities=False, no_network=True, huge_tree=False):
                            for r in e.findall(q("rPh")) + e.findall(q("phoneticPr")):  # la guía de lectura del japonés
                                e.remove(r)
                            text = etree.tostring(e, with_tail=False, encoding="utf-8").replace(own, b"", 1)
                            if e.prefix:
                                text = re.sub(rb"<(/?)" + e.prefix.encode() + b":", rb"<\1", text)
                            inside = text[text.index(b">") + 1:text.rindex(b"</")] if b"</" in text else b""
                            self.at.append(self.at[-1] + out.write(inside))
                            e.clear()
                            while e.getprevious() is not None:
                                del e.getparent()[0]
                except (ValueError, etree.XMLSyntaxError) as exc:
                    raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", book.name)) from exc
        self.file = path.open("rb")
        self.data = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ) if self.at[-1] else b""

    def __getitem__(self, i: int) -> str:
        return self.data[self.at[i]:self.at[i + 1]].decode("utf-8") if 0 <= i < len(self.at) - 1 else ""


class Piece(Bundle):
    """Un libro con una sola de sus hojas."""

    def __init__(self, book: Book, sheet: Sheet, texts: Texts, work: Path):
        self.base, self.sheet, self.texts, self.work = book, sheet, texts, work
        self.changed: dict[str, bytes | Path] = {}
        self.copied: dict[str, tuple[Package, str]] = {}
        self.types: dict[str, str] = {}
        self.dropped: set[str] = set()
        self.rels: dict[str, dict[str, Rel]] = {}
        self.away = self._away()
        self.lost = self.unsaved = self.lists = 0  # fórmulas que se quedan con su resultado, las que no lo tienen y listas desplegables
        self.shared: set[str] = set()
        self.books: set[int] = set()  # los otros libros que usan las fórmulas
        self.formulas = 0
        self.links: list = []
        self.meta = False
        self.values: set[int] = set()  # las imágenes y los tipos de datos de las celdas

    # --- Lo que se queda fuera ---

    def _away(self) -> Maps:
        """Lo que no está en este libro: las otras hojas, sus tablas y los nombres que llevan a ellas."""
        book, here = self.base, self.sheet.name.lower()
        m = Maps(sheets={s.name.lower(): GONE for s in book.sheets if s.name.lower() != here})
        mine = {r.target for r in book.relations(self.sheet.part).values() if r.kind == "table"}
        m.names = {name.lower(): GONE for part, name in book.tables.items() if part not in mine}
        local = {(e.get("name") or "").lower() for e in book.names_of() if e.get("localSheetId") == str(self.position)}
        shared = [((e.get("name") or "").lower(), e.text or "") for e in book.names_of() if e.get("localSheetId") is None]
        m.names |= {n: GONE for n, text in shared if "[" in text and n not in local}
        while new := {n: GONE for n, text in shared if n not in m.names and n not in local and m.formula(text) != text}:
            m.names |= new  # un nombre puede llevar a otro
        return m

    @property
    def position(self) -> int:
        r = next(i for i, r in self.base.rels.items() if r.target == self.sheet.part)
        return next(n for n, e in enumerate(self.base.document.iterfind(f"{q('sheets')}/{q('sheet')}")) if e.get(rel("id")) == r)

    def foreign(self, text: str) -> bool:
        return self.away.formulas and (INDIRECT.search(text) is not None or self.away.formula(text) != text)

    # --- Celdas ---

    def cells(self, text: str, values: bool) -> str:
        """Las celdas con sus textos dentro y, si se pide o si usan otras hojas, con el resultado en vez de la fórmula."""
        def cell(c: re.Match) -> str:
            p, attrs, inside = c["p"], c["attrs"], c["inside"]
            if inside is None:
                return c[0]
            if f := FORMULA.search(inside):
                self.formulas += 1
                group = _attr(f["attrs"], "si") if _attr(f["attrs"], "t") == "shared" else None
                if values or group in self.shared or (f["text"] and self.foreign(unescape(f["text"], ENTITIES))):
                    if group is not None:
                        self.shared.add(group)
                    self.lost += not values
                    inside = inside[: f.start()] + inside[f.end():]
                    if (result := VALUE.search(inside)) is None or (not result[2] and _attr(attrs, "t") != "str"):
                        self.unsaved += 1
                        inside = NO_VALUE.sub("", inside)
                    attrs = _without(attrs, "cm")
                    f = None
                elif f["text"] and "[" in f["text"]:
                    self.books |= {int(n) for n in re.findall(r"\[(\d+)\]", f["text"])}
            kind, value = _attr(attrs, "t"), VALUE.search(inside)
            if value and (kind == "s" or (kind == "str" and f is None)):
                said = self.texts[int(value[2])] if kind == "s" and value[2].strip().isdigit() else f'<t xml:space="preserve">{value[2]}</t>'
                space = f' xmlns="{S}"' if p else ""
                return f'<{p}c{_without(attrs, "t")} t="inlineStr"><is{space}>{said}</is></{p}c>'
            if "m=" in attrs:
                self.meta = self.meta or _attr(attrs, "cm") is not None
                self.values |= {int(n) for n in [_attr(attrs, "vm") or ""] if n.isdigit()}
            return f"<{p}c{attrs}>{inside}</{p}c>"

        return CELL.sub(cell, text)

    # --- Lo de detrás de las celdas ---

    def tail(self, opening: str, text: str) -> list:
        """Lo que hay detrás de las celdas, sin lo que lleva a otras hojas."""
        end = END.match(text)
        root = parse((opening + (text[end.end():] if end else text)).encode("utf-8"))
        for e in list(root):
            name = etree.QName(e).localname if isinstance(e.tag, str) else ""
            if name in ("customSheetViews", ""):
                root.remove(e)
            elif name in ("conditionalFormatting", "dataValidations", "hyperlinks"):
                for rule in list(e):
                    said = [n.text or "" for n in rule.iter(etree.Element) if etree.QName(n).localname in ("formula", "formula1", "formula2", "f")]
                    place = rule.get("location")
                    if any(map(self.foreign, said)) or (place and not rule.get(rel("id")) and self.away.location(place) != place):
                        self.lists += name == "dataValidations"
                        e.remove(rule)
                if not len(e):
                    root.remove(e)
                elif e.get("count") is not None:
                    e.set("count", str(len(e)))
            elif name == "extLst":
                self._extensions(e)
                if not len(e):
                    root.remove(e)
            if name == "hyperlinks":
                self.links = list(e)
        return list(root)

    def _extensions(self, ext) -> None:
        """Las reglas, las listas y los minigráficos de Excel 2010 en adelante; las segmentaciones necesitan una caché del libro."""
        units, groups = ("cfRule", "dataValidation", "sparkline"), {"conditionalFormattings", "dataValidations", "sparklineGroups"}
        for e in list(ext.iter(etree.Element)):
            if etree.QName(e).localname == "f" and e.text and self.foreign(e.text):
                unit = next((x for x in e.iterancestors() if etree.QName(x).localname in units), None)
                if unit is not None and unit.getparent() is not None:
                    self.lists += etree.QName(unit).localname == "dataValidation"
                    unit.getparent().remove(unit)
        for e in list(ext):
            names = {etree.QName(x).localname for x in e.iter(etree.Element)}
            if names & {"slicerList", "timelineRefs"} or (names & groups and not names & set(units)):
                ext.remove(e)
                continue
            for group in [x for x in e.iter(etree.Element) if etree.QName(x).localname in ("conditionalFormatting", "sparklineGroup")]:
                if not any(etree.QName(x).localname in units for x in group.iter(etree.Element)):
                    group.getparent().remove(group)
            for group in (x for x in e.iter(etree.Element) if etree.QName(x).localname == "dataValidations"):
                group.set("count", str(len(group)))

    # --- Las otras partes ---

    def _chart(self, root) -> None:
        """Un gráfico que toma datos de otra hoja se queda con los que tiene guardados."""
        for ext in list(root.iter(f"{{{C}}}ext")):
            if any(self.foreign(e.text or "") for e in ext.iter(etree.Element) if etree.QName(e).localname in ("f", "sqref")):
                ext.getparent().remove(ext)
        for f in list(root.iter(f"{{{C}}}f")):
            source = f.getparent()
            owner = source.getparent() if source is not None else None
            if not f.text or owner is None or not self.foreign(f.text):
                continue
            kind, cache = etree.QName(source).localname, next((e for e in source if etree.QName(e).localname.endswith("Cache")), None)
            if etree.QName(owner).localname == "tx":
                owner.replace(source, self._said(cache, etree.QName(owner.getparent()).localname == "ser"))
            elif kind == "multiLvlStrRef":
                literal = etree.Element(f"{{{C}}}strLit")
                level = next(cache.iter(f"{{{C}}}lvl"), ()) if cache is not None else ()
                literal.extend([*(cache.findall(f"{{{C}}}ptCount") if cache is not None else ()), *level])
                owner.replace(source, literal)
            elif kind in ("numRef", "strRef"):
                literal = cache if cache is not None else etree.Element("nada")
                literal.tag = f"{{{C}}}{'numLit' if kind == 'numRef' else 'strLit'}"
                owner.replace(source, literal)

    @staticmethod
    def _said(cache, series: bool):
        """El nombre de una serie, o un título, escrito en vez de tomado de una celda."""
        v = next(cache.iter(f"{{{C}}}v"), None) if cache is not None else None
        text = (v.text if v is not None else None) or ""
        if series:
            new = etree.Element(f"{{{C}}}v")
            new.text = text
            return new
        new = etree.Element(f"{{{C}}}rich", nsmap={"a": A})
        etree.SubElement(new, f"{{{A}}}bodyPr")
        etree.SubElement(etree.SubElement(etree.SubElement(new, f"{{{A}}}p"), f"{{{A}}}r"), f"{{{A}}}t").text = text
        return new

    def _table(self, part: str, ref: str | None) -> bytes:
        root = parse(self.base.zf.read(part))
        for name in ("tableType", "connectionId"):
            root.attrib.pop(name, None)
        for e in root.iter(q("tableColumn")):
            e.attrib.pop("queryTableFieldId", None)
            for f in e.findall(q("calculatedColumnFormula")) + e.findall(q("totalsRowFormula")):
                if ref or self.foreign(f.text or ""):
                    e.remove(f)
            if ref:
                for name in ("totalsRowFunction", "totalsRowLabel"):
                    e.attrib.pop(name, None)
        if ref:
            root.set("ref", ref)
            for name in ("totalsRowCount", "totalsRowShown"):
                root.attrib.pop(name, None)
            for e in list(root):
                if e.tag == q("autoFilter"):
                    e.set("ref", ref)
                    for c in list(e):  # las filas que ocultaba el filtro se enseñan
                        e.remove(c)
                elif e.tag == q("sortState"):
                    root.remove(e)
        return written(root)

    def _wanted(self, owner: str, r: Rel) -> bool:
        book = self.base
        if r.outside:
            return True
        if r.target not in book.names or r.kind in SLICERS or r.kind == "customXml":
            return False
        if r.kind == "pivotTable":
            return any(self._cache_here(c.target) for c in book.relations(r.target).values() if c.kind == "pivotCacheDefinition")
        if not owner:
            return r.kind != "thumbnail"  # la miniatura es de la primera hoja
        if owner == book.main:
            if r.kind in ("worksheet", "chartsheet", "dialogsheet"):
                return r.target == self.sheet.part
            if r.kind in RICH:
                return bool(self.values) or (self.meta and r.kind == "sheetMetadata")
            if r.kind == "externalLink":
                return bool(self.books)
            return r.kind in KEPT and (r.kind != "pivotCacheDefinition" or r.target in self.caches)
        return True

    def _cache_here(self, part: str) -> bool:
        """Si los datos de una tabla dinámica están en esta hoja. Los de otra irían dentro del archivo sin que se viera."""
        if part not in self.base.caches:
            return False
        source = parse(self.base.zf.read(part)).find(f"{q('cacheSource')}/{q('worksheetSource')}")
        if source is None or source.get(rel("id")):
            return False
        where, name = (source.get("sheet") or "").lower(), (source.get("name") or "").lower()
        return where == self.sheet.name.lower() if where else bool(name) and name not in self.away.names

    # --- Montaje ---

    def assemble(self, body: Path, dst: Path, rels: dict[str, Rel] | None = None, tables: dict[str, str] | None = None) -> None:
        """El libro. Con `rels` y `tables`, solo eso de lo que cuelga de la hoja, y las tablas con esas celdas: son parte de sus filas."""
        book, whole = self.base, rels is None
        mine = book.relations(self.sheet.part) if whole else rels
        self.caches = {c.target for r in mine.values() if r.kind == "pivotTable" and self._wanted(self.sheet.part, r)
                       for c in book.relations(r.target).values()}
        images = self._images()
        reached, waiting = set(), ["", book.main]
        while waiting:
            part = waiting.pop()
            if part in reached:
                continue
            reached.add(part)
            own = {i: r for i, r in (mine if part == self.sheet.part else images.get(part) or book.relations(part)).items() if self._wanted(part, r)}
            self.rels[part] = {i: replace(r, target="#A1") if r.outside and not r.external and self.away.location(r.target[1:]) != r.target[1:] else r
                               for i, r in own.items()}
            waiting += [r.target for r in own.values() if not r.outside]
            self._part(part, tables or {})
        self.changed[self.sheet.part] = body
        folders = [posixpath.split(part) for part in reached if self.rels[part]]
        keep = reached | {posixpath.join(folder, "_rels", f"{name}.rels") for folder, name in folders}
        self.dropped = {n for n in book.names if n not in keep and n != "[Content_Types].xml"}
        self.changed[book.main] = self._workbook(whole)
        self.save(dst)

    def _images(self) -> dict[str, dict[str, Rel]]:
        """Las imágenes metidas en celdas están todas juntas: las de otras hojas se cambian por una de esta, y así no van en el archivo."""
        book = self.base
        parts = {r.kind: r.target for r in book.rels.values() if r.kind in RICH and r.target in book.names}
        if not self.values or not {"sheetMetadata", "rdRichValue", "richValueRel"} <= parts.keys():
            return {}
        meta, rich, links = (parse(book.zf.read(parts[k])) for k in ("sheetMetadata", "rdRichValue", "richValueRel"))
        future = next((e for e in meta.iter(q("futureMetadata")) if e.get("name") == "XLRICHVALUE"), None)
        blocks = [[int(e.get("i") or -1) for e in bk.iter(etree.Element) if etree.QName(e).localname == "rvb"] for bk in future] if future is not None else []
        cells = meta.find(q("valueMetadata"))
        used: set[int] = set()
        for n, bk in enumerate(cells if cells is not None else (), 1):
            if n in self.values:
                used.update(i for rc in bk.iter(q("rc")) if (v := int(rc.get("v") or -1)) in range(len(blocks)) for i in blocks[v])
        mine = {int(v.text) for n, rv in enumerate(rich) if n in used for v in rv if (v.text or "").isdigit()}
        ids = [e.get(rel("id")) for e in links]
        rels = book.relations(parts["richValueRel"])
        kept = {ids[i] for i in mine if i < len(ids)} & rels.keys()
        if not kept:
            return {}
        shown = rels[min(kept)]
        return {parts["richValueRel"]: {i: r if i in kept else shown for i, r in rels.items()}}

    def _part(self, part: str, tables: dict[str, str]) -> None:
        book, kind = self.base, self.base.type_of(part)
        if kind.endswith("spreadsheetml.table+xml"):
            self.changed[part] = self._table(part, tables.get(part))
        elif part == "docProps/app.xml":  # lleva los nombres de todas las hojas
            data = book.zf.read(part).decode("utf-8", "replace")
            self.changed[part] = re.sub(r"<(HeadingPairs|TitlesOfParts)>.*?</\1>", "", data, flags=re.S).encode()
        elif kind.endswith("externalLink+xml"):
            order = [book.rels.get(e.get(rel("id"), "")) for e in self.base.document.iterfind(f"{q('externalReferences')}/{q('externalReference')}")]
            if not any(r is not None and r.target == part and n in self.books for n, r in enumerate(order, 1)):
                root = parse(book.zf.read(part))  # tiene que seguir en su sitio, pero sin los datos que usaban las otras hojas
                for e in list(root.iter(q("sheetDataSet"), q("sheetNames"), q("definedNames"))):
                    e.getparent().remove(e)
                self.changed[part] = written(root)
        elif ".drawing" in kind and kind.endswith("+xml"):
            root = parse(book.zf.read(part))
            self._chart(root)
            for e in root.iter(etree.Element):
                if self.foreign(e.get("textlink") or ""):
                    e.attrib.pop("textlink")
            for e in list(root):
                if any(etree.QName(n).localname in ("slicer", "timeslicer") for n in e.iter(etree.Element)):
                    root.remove(e)
            self.changed[part] = written(root)

    def _workbook(self, whole: bool) -> bytes:
        root, position = copy.deepcopy(self.base.document), str(self.position)
        kept = {i for i in self.rels[self.base.main]}
        for e in list(root.find(q("sheets"))):
            if e.get(rel("id")) in kept:
                e.attrib.pop("state", None)
            else:
                e.getparent().remove(e)
        for e in list(root):
            name = etree.QName(e).localname if isinstance(e.tag, str) else ""
            if name in ("customWorkbookViews", "smartTagPr", "smartTagTypes", "webPublishObjects", "functionGroups"):
                root.remove(e)
            elif name == "bookViews":
                for view in e:
                    for n in ("activeTab", "firstSheet"):
                        view.attrib.pop(n, None)
            elif name in ("pivotCaches", "externalReferences"):
                for x in list(e):
                    if x.get(rel("id")) not in kept:
                        e.remove(x)
            elif name == "definedNames":
                for x in list(e):
                    local, called = x.get("localSheetId"), (x.get("name") or "").lower()
                    gone = local != position if local is not None else called in self.away.names
                    if gone or self.foreign(x.text or "") or not (whole or called == "_xlnm.print_titles" or "!" not in (x.text or "")):
                        e.remove(x)
                    elif local is not None:
                        x.set("localSheetId", "0")
            elif name == "extLst":
                for x in list(e):
                    if any(n.get(rel("id")) for n in x.iter(etree.Element)):
                        e.remove(x)
            if name in ("pivotCaches", "externalReferences", "definedNames", "extLst") and not len(e):
                root.remove(e)
        return written(root)


OPENING = re.compile(rf"<(?:\w+:)?(?:worksheet|chartsheet)(?=[\s/>]){ATTRS}>")
CLOSING = re.compile(r"</[\w:]+>\s*$")


def _head(book: Book, text: str) -> tuple[str, str]:
    """Lo de antes de las celdas y la etiqueta que abre la hoja, con sus espacios de nombres."""
    text = re.sub(r"^\s*<\?xml[^>]*\?>", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', text.lstrip("\ufeff"))
    found = OPENING.search(text)
    if found is None or "<!DOCTYPE" in text[: found.start()]:
        raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", book.name))
    return text, found[0]


def _closed(book: Book, text: str) -> str:
    if (end := CLOSING.search(text)) is None:
        raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", book.name))
    return end[0]


def _xml(e) -> str:
    return etree.tostring(e, encoding="unicode", with_tail=False)


def _one_sheet(book: Book, sheet: Sheet, texts: Texts, work: Path, dst: Path) -> Piece:
    """Una hoja en su libro, tal como está."""
    piece = Piece(book, sheet, texts, work)
    body, opening = work / "hoja.xml", ""
    with _text_of(book.zf, sheet.part) as source, body.open("w", encoding="utf-8", newline="") as sink:
        for where, text in _pieces(source):
            if where == "head":
                text, opening = _head(book, text)
            elif where == "rows":
                text = piece.cells(text, False)
            elif opening:
                end = END.match(text)
                text = (end[0] if end else "") + "".join(map(_xml, piece.tail(opening, text))) + _closed(book, text)
            else:  # una hoja de gráfico no tiene celdas
                text = _head(book, text)[0]
            sink.write(text)
    piece.assemble(body, dst)
    body.unlink()
    return piece


# --- Las filas de una hoja --------------------------------------------------------------------------------------------


class Rows:
    """Las filas de una hoja, repartidas: a qué archivo va cada una, y en qué sitio."""

    def __init__(self, ctx: ToolContext, book: Book, sheet: Sheet, path: Path, texts: Texts):
        self.ctx, self.o, self.book, self.sheet, self.path, self.texts = ctx, ctx.options, book, sheet, path, texts
        self.piece = Piece(book, sheet, texts, ctx.work)
        head = tail = ""
        with _text_of(book.zf, sheet.part) as source:
            for where, text in _pieces(source):
                head, tail = (text if where == "head" else head), (text if where == "tail" else tail)
        head, self.opening = _head(book, head)
        self.closing = ((end := END.match(tail)) and end[0] or ""), _closed(book, tail)
        self.items = [e for e in self.piece.tail(self.opening, tail) if etree.QName(e).localname in WHOLE_SHEET]
        self.merges = [range_boundaries(m.get("ref")) for e in self.items if e.tag == q("mergeCells") for m in e]
        self.tables = self._tables() if self.o.encabezado else []
        self.filtered = any(True for e in self.items for _ in e.iter(q("filterColumn"))) or any(t[3] for t in self.tables)
        self.frozen = self._frozen(head)
        self.head = self._still(head)
        self.share = Share(self.o, ctx.locale)
        self.top = 0  # filas que van en todos: los títulos y lo que tengan encima
        try:
            self.where = self._shared_out()
        except (zipfile.BadZipFile, KeyError, ValueError, OSError, TypeError, StopIteration) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", book.name)) from exc
        self._rules_that_stay()

    def _tables(self) -> list[tuple[str, str, tuple[int, int, int, int], bool]]:
        """Las tablas de la hoja con fila de títulos: su identificador, su parte, sus celdas sin la fila de totales y si tienen un filtro puesto."""
        found = []
        for i, r in self.book.relations(self.sheet.part).items():
            if r.kind == "table" and r.target in self.book.names:
                root = parse(self.book.zf.read(r.target))
                c1, r1, c2, r2 = range_boundaries(root.get("ref") or "A1")
                if root.get("headerRowCount") != "0":
                    found.append((i, r.target, (c1, r1, c2, r2 - (root.get("totalsRowCount") == "1")), next(root.iter(q("filterColumn")), None) is not None))
        return found

    @staticmethod
    def _frozen(head: str) -> int:
        """La última fila inmovilizada, o cero."""
        pane = re.search(rf"<(?:\w+:)?pane(?=\s)({ATTRS})/?>", head)
        if pane is None or _attr(pane[1], "state") not in ("frozen", "frozenSplit"):
            return 0
        view = re.search(rf"<(?:\w+:)?sheetView(?=\s)({ATTRS})/?>", head)
        corner = re.search(r"\d+", (_attr(view[1], "topLeftCell") if view else None) or "1")
        return int(float(_attr(pane[1], "ySplit") or 0)) + int(corner[0] if corner else 1) - 1

    def _headings(self, sample: list[list]) -> int:
        """La fila de los títulos. Muchas veces el libro la dice: es la de la tabla, la del filtro, la que se repite al imprimir o la última
        de las inmovilizadas; si no, se busca la primera que parece de una tabla."""
        from tools.utils.datos import table_start

        if self.tables:
            return min(t[2][1] for t in self.tables)
        said = [range_boundaries(e.get("ref") or "A1")[1] for e in self.items if e.tag == q("autoFilter")]
        for e in self.book.names_of():
            if (e.get("name") or "").lower() == "_xlnm.print_titles" and e.get("localSheetId") == str(self.piece.position):
                said += [int(n) for n in re.findall(r"\$?\d+:\$?(\d+)$", e.text or "")]
        return next((n for n in (*said, self.frozen) if 0 < n <= min(FAR, len(sample))), table_start(sample) + 1)

    def _titles(self, sample: list[list]) -> list[str]:
        from tools.utils.datos import cell_text

        titles = [cell_text(v) for v in sample[self.top - 1]]
        for c1, r1, _, r2 in self.merges:  # una celda combinada con la fila de encima tiene el título allí
            if r1 < self.top <= r2 and c1 <= len(titles):
                titles[c1 - 1] = cell_text(sample[r1 - 1][c1 - 1])
        return titles

    def _rules_that_stay(self) -> None:
        """Quita las reglas que miran una celda de una fila repartida, que ahora puede estar en otro archivo, y las listas sacadas de ellas."""
        for e in list(self.items):
            for rule in list(e) if etree.QName(e).localname in ("conditionalFormatting", "dataValidations") else ():
                said = [f.text or "" for f in rule.iter(q("formula"), q("formula1"), q("formula2"))] + [v.get("val") or "" for v in rule.iter(q("cfvo"))]
                is_list = rule.get("type") == "list"
                if any(int(n) > self.top for text in said for n in (CELLS if is_list else FIXED).findall(re.sub(r'"[^"]*"', "", text))):
                    self.piece.lists += is_list
                    e.remove(rule)
            if etree.QName(e).localname in ("conditionalFormatting", "dataValidations") and not len(e):
                self.items.remove(e)

    def _still(self, head: str) -> str:
        """La hoja abierta por el principio y sin medidas, que ya no son esas."""
        head = re.sub(rf"<(?:\w+:)?dimension(?=[\s/>]){ATTRS}/>", "", head)
        head = re.sub(rf"<((?:\w+:)?)selection(?=[\s/>]){ATTRS}(?:/>|></\1selection>)", "", head)

        def view(m: re.Match) -> str:
            attrs = _without(m[2], "topLeftCell")
            if m[1].endswith("pane") and _attr(attrs, "state") in ("frozen", "frozenSplit"):
                x, y = (int(float(_attr(attrs, n) or 0)) for n in ("xSplit", "ySplit"))
                attrs = f'{attrs.rstrip()} topLeftCell="{get_column_letter(x + 1)}{y + 1}"'
            return f"<{m[1]}{attrs}{m[3]}>"

        head = re.sub(rf"<((?:\w+:)?(?:sheetView|pane))(?=[\s/>])({ATTRS})(/?)>", view, head)
        if self.filtered:
            head = re.sub(rf"<((?:\w+:)?sheetPr)(?=\s)({ATTRS})(/?)>", lambda m: f"<{m[1]}{_without(m[2], 'filterMode')}{m[3]}>", head)
        return head

    def _shared_out(self) -> array:
        """El archivo de cada fila de la hoja, por su número."""
        import openpyxl

        from tools.utils.datos import cell_text

        values = openpyxl.load_workbook(self.path, read_only=True, data_only=True)
        ws = next(ws for ws in values.worksheets if getattr(ws, "_worksheet_path", "").lstrip("/") == self.sheet.part)
        ws.reset_dimensions()  # hay programas que escriben una dimensión falsa (D-277)
        column, by_column = 0, self.o.modo == "columna"
        sample = [list(row) for row in islice(ws.iter_rows(values_only=True), SAMPLE)]
        if self.o.encabezado:
            self.top = self._headings(sample)
        if by_column:
            titles = self._titles(sample) if 0 < self.top <= len(sample) else [""] * max(map(len, sample), default=0)
            column = find_column(titles, self.o.columna)
        # En una celda combinada hacia abajo solo tiene valor la primera fila, pero es de todas.
        joined = {r: r1 for c1, r1, c2, r2 in self.merges if by_column and c1 <= column + 1 <= c2 and r1 > self.top for r in range(r1 + 1, r2 + 1)}
        totals = {t[2][3] + 1 for t in self.tables if self._totals(t[1])}
        where, seen = array("H"), {}
        for n, row in enumerate(ws.iter_rows(values_only=True), 1):
            if n <= self.top:
                where.append(ALL)
            elif n in totals or all(v is None or v == "" for v in row):
                where.append(NONE)
            else:
                value = cell_text(row[column]) if by_column and column < len(row) else ""
                if by_column and n in joined:
                    value = seen.get(joined[n], value)
                elif joined:
                    seen[n] = value
                where.append(self.share.see(value))
        values.close()
        part, n = self.share.ready(), 0
        if not by_column:
            for i, k in enumerate(where):
                if k < NONE:
                    where[i], n = part(n, ""), n + 1
        return where

    def _totals(self, part: str) -> bool:
        return parse(self.book.zf.read(part)).get("totalsRowCount") == "1"

    # --- Escritura ---

    def write(self, outputs: list[dict]) -> None:
        count = len(outputs)
        bodies = [self.ctx.work / f"filas-{k}.xml" for k in range(count)]
        waiting, held, last = [[self.head] for _ in bodies], [0] * count, [self.top] * count

        def flush(k: int) -> None:
            with bodies[k].open("a", encoding="utf-8", newline="") as out:  # se abre y se cierra: pueden ser quinientos a la vez
                out.write("".join(waiting[k]))
            waiting[k], held[k] = [], 0

        done = 0
        with _text_of(self.book.zf, self.sheet.part) as source:
            for where, text in _pieces(source):
                if where != "rows":
                    continue
                for row in ROW.finditer(self.piece.cells(text, True)):
                    said = _attr(row["attrs"], "r")
                    done = int(said) if said and said.isdigit() else done + 1
                    k = self.where[done - 1] if done <= len(self.where) else NONE
                    if k == NONE:
                        continue
                    if k == ALL:
                        for lines in waiting:
                            lines.append(row[0])
                        continue
                    last[k] += 1
                    waiting[k].append(line := self._moved(row, last[k]))
                    held[k] += len(line)
                    if held[k] > 1 << 16:
                        flush(k)
                self.ctx.report(0.5 + 0.2 * min(1, done / len(self.where)), None)
        rows = [array("L", range(1, self.top + 1)) for _ in bodies]
        for n, k in enumerate(self.where, 1):
            if k < NONE:
                rows[k].append(n)
        links = self._links()
        for k, out in enumerate(outputs):
            flush(k)
            piece = Piece(self.book, self.sheet, self.texts, self.ctx.work)
            piece.meta, piece.values = self.piece.meta, self.piece.values
            tail, rels, tables = self._tail(rows[k], links.get(k, []))
            with bodies[k].open("a", encoding="utf-8", newline="") as f:
                f.write(self.closing[0] + tail + self.closing[1])
            piece.assemble(bodies[k], Path(out["path"]), rels, tables)
            bodies[k].unlink()
            self.ctx.report(0.7 + 0.3 * (k + 1) / count, None)

    def _moved(self, row: re.Match, n: int) -> str:
        """La fila con su número nuevo."""
        p, attrs = row["p"], _without(row["attrs"], *(("r", "hidden") if self.filtered else ("r",)))
        cells = PLACED.sub(rf"\g<1>{n}", row["cells"] or "")
        return f'<{p}row r="{n}"{attrs}>{cells}</{p}row>'

    def _links(self) -> dict[int, list]:
        """Los enlaces a páginas y direcciones de correo, según la fila en que están."""
        found: dict[int, list] = {}
        for e in self.piece.links:
            c1, r1, c2, r2 = range_boundaries(e.get("ref") or "A1")
            if e.get(rel("id")) and r1 == r2 and r1 <= len(self.where) and (k := self.where[r1 - 1]) != NONE:
                for part in range(len(self.share.labels)) if k == ALL else (k,):
                    found.setdefault(part, []).append((e, c1, r1, c2))
        return found

    def _tail(self, rows: array, links: list) -> tuple[str, dict[str, Rel], dict[str, str]]:
        """Lo de detrás de las celdas para un archivo que tiene esas filas."""

        def span(r1: int, r2: int) -> tuple[int, int] | None:
            """En qué filas quedan las que iban de una a otra."""
            first, end = bisect_left(rows, r1) + 1, bisect_right(rows, r2)
            return (first, EXCEL_ROWS if r2 >= max(len(self.where), EXCEL_ROWS) else end) if first <= end or r2 >= EXCEL_ROWS else None

        def area(c1: int, r1: int, c2: int, r2: int) -> str | None:
            if (new := span(r1, r2)) is None:
                return None
            a, b = f"{get_column_letter(c1)}{new[0]}", f"{get_column_letter(c2)}{new[1]}"
            return a if a == b else f"{a}:{b}"

        own, out, rels, tables = self.book.relations(self.sheet.part), [], {}, {}
        placed = False
        for e in self.items:
            name = etree.QName(e).localname
            if not placed and WHOLE_SHEET.index(name) > WHOLE_SHEET.index("dataValidations"):
                out.append(self._linked(links, span, own, rels))
                placed = True
            if name in ("printOptions", "pageMargins", "headerFooter", "sheetProtection", "phoneticPr"):
                out.append(_xml(e))
                continue
            e = copy.deepcopy(e)
            if name == "pageSetup":
                e.attrib.pop(rel("id"), None)
            elif name == "autoFilter":
                new = area(*range_boundaries(e.get("ref") or "A1"))
                if new is None or ":" not in new:
                    continue
                e.set("ref", new)
                for c in list(e):
                    e.remove(c)
            elif name == "mergeCells":
                for m in list(e):
                    new = area(*range_boundaries(m.get("ref")))
                    if new is None or ":" not in new:
                        e.remove(m)
                    else:
                        m.set("ref", new)
                e.set("count", str(len(e)))
            elif name == "tableParts":
                for t in list(e):
                    table = next((x for x in self.tables if x[0] == t.get(rel("id")) and x[2][1] == self.top), None)
                    if table is None:
                        e.remove(t)
                        continue
                    c1, r1, c2, r2 = table[2]
                    last = max(r1 + 1, (span(r1, r2) or (0, 0))[1])  # una tabla tiene por lo menos una fila
                    tables[table[1]] = f"{get_column_letter(c1)}{r1}:{get_column_letter(c2)}{last}"
                    rels[table[0]] = own[table[0]]
                e.set("count", str(len(e)))
            else:
                for rule in [e] if name == "conditionalFormatting" else list(e):
                    if not self._ruled(rule, area) and rule is not e:
                        e.remove(rule)
                if name == "dataValidations":
                    e.set("count", str(len(e)))
                elif e.get("sqref") is None:
                    continue
            if len(e) or name in ("pageSetup", "autoFilter"):
                out.append(_xml(e))
        if not placed:
            out.append(self._linked(links, span, own, rels))
        return "".join(out), rels, tables

    def _linked(self, links: list, span, own: dict[str, Rel], rels: dict[str, Rel]) -> str:
        group = etree.Element(q("hyperlinks"), nsmap={None: S, "r": R})
        for e, c1, r1, c2 in links:
            if new := span(r1, r1):
                e = copy.deepcopy(e)
                e.set("ref", f"{get_column_letter(c1)}{new[0]}" + (f":{get_column_letter(c2)}{new[0]}" if c2 > c1 else ""))
                group.append(e)
                rels[e.get(rel("id"))] = own[e.get(rel("id"))]
        return _xml(group) if len(group) else ""

    def _ruled(self, rule, area) -> bool:
        """Una regla de formato o de validación, puesta en las celdas que quedan; sus fórmulas se cuentan desde la primera."""
        from openpyxl.formula.translate import Translator, TranslatorError

        old = [range_boundaries(x) for x in (rule.get("sqref") or "").split()]
        new = [x for x in (area(*b) for b in old) if x]
        if not new:
            rule.attrib.pop("sqref", None)
            return False
        rule.set("sqref", " ".join(new))
        said = [f for f in rule.iter(q("formula"), q("formula1"), q("formula2")) if f.text]
        first, now = min(b[1] for b in old), min(range_boundaries(x)[1] for x in new)
        for f in said if first != now else ():
            try:
                f.text = Translator("=" + f.text, origin=f"A{first}").translate_formula(f"A{now}")[1:]
            except TranslatorError:  # compara con una fila de más arriba de las que hay en este archivo
                rule.attrib.pop("sqref", None)
                return False
        for ext in list(rule.iter(q("extLst"))):  # la barra de datos de Excel 2010 está en otra parte de la hoja, que no va
            ext.getparent().remove(ext)
        return True


# --- El trabajo -------------------------------------------------------------------------------------------------------


def _open_sheet(book: Book) -> Sheet:
    """La hoja que estaba abierta o, si es un gráfico, la primera con celdas que se vea."""
    view = next(book.document.iter(q("workbookView")), None)
    active = (view.get("activeTab") or "0") if view is not None else "0"
    order = [e.get(rel("id")) for e in book.document.iterfind(f"{q('sheets')}/{q('sheet')}")]
    target = book.rels[order[int(active)]].target if active.isdigit() and int(active) < len(order) and order[int(active)] in book.rels else ""
    usable = [s for s in book.sheets if s.kind == "worksheet"]
    seen = [s for s in usable if s.state in (None, "visible")] or usable
    if not seen:
        raise ToolError(ErrorCode.CORRUPT_FILE, "split_empty")
    return next((s for s in seen if s.part == target), seen[0])


def _has_something(path: Path, book: Book, sheet: Sheet) -> bool:
    kinds = {r.kind for r in book.relations(sheet.part).values()}
    return sheet.kind == "chartsheet" or bool(kinds & {"drawing", "legacyDrawing", "pivotTable", "table"}) or _scan(path, sheet.part)[1] > 0


def _by_sheets(ctx: ToolContext, book: Book, path: Path, texts: Texts, name: str) -> list[dict]:
    from tools.utils.datos import listed

    t = NOTES.get(ctx.locale, NOTES["es"])
    known = [s for s in book.sheets if s.kind in ("worksheet", "chartsheet")]
    shown = [s for s in known if s.state in (None, "visible")]
    sheets = [s for s in shown if _has_something(path, book, s)]
    if len(sheets) < 2:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "split_one_sheet" if sheets else "split_empty")
    share = Share(ctx.options, ctx.locale)
    for s in sheets:
        share.named(s.name)
    outputs = share.outputs(ctx, name, "xlsx")
    lost = unsaved = lists = 0
    for k, (sheet, out) in enumerate(zip(sheets, outputs, strict=True)):
        ctx.report(0.3 + 0.7 * k / len(sheets), None)
        piece = _one_sheet(book, sheet, texts, ctx.work, Path(out["path"]))
        lost, unsaved, lists = lost + piece.lost, unsaved + piece.unsaved, lists + piece.lists
    notes = [t["sheets"].format(n=len(sheets))]
    if hidden := [s.name for s in known if s not in shown]:
        notes.append(t["hidden"].format(names=listed(hidden, ctx.locale)))
    if empty := [s.name for s in shown if s not in sheets]:
        notes.append(t["empty"].format(names=listed(empty, ctx.locale)))
    for key, n in (("values", lost), ("lists", lists), ("formulas", unsaved)):
        if n:
            notes.append(t[key].format(n=n))
    return handed_over(ctx, name, outputs, " ".join(notes))


def _by_rows(ctx: ToolContext, book: Book, path: Path, texts: Texts, name: str) -> list[dict]:
    t, sheet = NOTES.get(ctx.locale, NOTES["es"]), _open_sheet(book)
    rows = Rows(ctx, book, sheet, path, texts)
    outputs = rows.share.outputs(ctx, name, "xlsx")
    rows.write(outputs)
    notes = [summary(ctx, rows.share.rows, len(outputs))]
    if len([s for s in book.sheets if s.state in (None, "visible")]) > 1:
        notes.append(t["open"].format(name=sheet.name))
    if rows.piece.formulas:
        notes.append(t["rows"])
    if rows.filtered:
        notes.append(t["filter"])
    if {r.kind for r in book.relations(sheet.part).values()} & {"drawing", "comments", "pivotTable"}:
        notes.append(t["drawings"])
    for key, n in (("lists", rows.piece.lists), ("formulas", rows.piece.unsaved)):
        if n:
            notes.append(t[key].format(n=n))
    return handed_over(ctx, name, outputs, " ".join(notes))


def run(ctx: ToolContext) -> list[dict]:
    [inp] = ctx.inputs
    ctx.work.mkdir(parents=True, exist_ok=True)
    path = _as_xlsx(ctx, inp, 0, True)
    with zipfile.ZipFile(path) as zf:
        if sum(i.file_size for i in zf.infolist() if i.filename.endswith(".xml") and not STREAMED.search(i.filename)) > MAX_XML:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "split_big")
    book = Book(path, inp.name)
    texts = Texts(book, ctx.work / "textos.txt")
    ctx.report(0.3, None)
    outputs = (_by_sheets if ctx.options.modo == "hojas" else _by_rows)(ctx, book, path, texts, inp.name)
    book.zf.close()
    return outputs
