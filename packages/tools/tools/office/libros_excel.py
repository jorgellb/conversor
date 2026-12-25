"""Las hojas de varios libros de Excel en uno (D-477), sin pasar por ningún programa: se copian las partes del XLSX y se cambia lo
que choca o se numera de corrido (estilos, textos compartidos, nombres de hojas, tablas y rangos, tablas dinámicas).

Una hoja puede ocupar cientos de megas: se lee y se escribe por trozos, sin montar el árbol.
"""
from __future__ import annotations

import colorsys
import io
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from xml.sax.saxutils import escape, unescape

from lxml import etree
from openpyxl.styles.colors import COLOR_INDEX
from openpyxl.styles.numbers import BUILTIN_FORMATS

from core.errors import ErrorCode, ToolError, file_detail
from tools.office.opc import Bundle, Package, R, Rel, Theme, parse, spell_out_chart, theme_of, untheme_drawing, written

S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
SML = "application/vnd.openxmlformats-officedocument.spreadsheetml"
CHUNK = 4 << 20
NAME_LENGTH = 31
# El nombre que pone cada Excel a una hoja nueva: no dice nada, y con un libro por mes salen doce iguales.
GENERIC = re.compile(r"(hoja|sheet|tabelle|feuil|foglio|planilha|folha|full|blad|arkusz|лист)[ _]?\d*", re.I)
BOOK_ORDER = ("fileVersion", "fileSharing", "workbookPr", "workbookProtection", "bookViews", "sheets", "functionGroups", "externalReferences",
              "definedNames", "calcPr", "oleSize", "customWorkbookViews", "pivotCaches", "smartTagPr", "smartTagTypes", "webPublishing",
              "fileRecoveryPr", "webPublishObjects", "extLst")
STYLE_ORDER = ("numFmts", "fonts", "fills", "borders", "cellStyleXfs", "cellXfs", "cellStyles", "dxfs", "tableStyles", "colors", "extLst")
THEME_ORDER = ("lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink")
# Lo que cuelga del libro y solo hace falta para celdas con imágenes o tipos de datos.
RICH = {"sheetMetadata", "rdRichValue", "rdRichValueStructure", "rdRichValueTypes", "richValueRel", "rdarray", "richStyles"}
# Segmentaciones y escalas de tiempo: necesitan una caché del libro. Sin ella Excel da el libro por dañado, así que no se llevan.
SLICERS = {"slicer", "timeline", "queryTable"}
DATE_SHIFT = 1462  # días entre los dos calendarios de Excel, el de 1900 y el de 1904
BUILTIN_DATES = {*range(14, 23), *range(27, 37), *range(45, 48), *range(50, 59)}

# Lo que ocupa una cifra en cada letra, en partes de su tamaño: el ancho de una columna se guarda en cifras de la letra «Normal»
# del libro (ECMA-376, 18.3.1.13). De las demás se supone la mitad, como en casi todas.
DIGIT = {"calibri": 0.507, "arial": 0.556, "arial narrow": 0.456, "cambria": 0.554, "verdana": 0.636, "tahoma": 0.546, "georgia": 0.614,
         "segoe ui": 0.539, "trebuchet ms": 0.524, "century gothic": 0.554, "courier new": 0.6, "consolas": 0.55, "helvetica": 0.556,
         "geneva": 0.6, "liberation sans": 0.556, "carlito": 0.507}

ATTRS = r"""(?:[^>"'/]++|"[^"]*+"|'[^']*+'|/(?!>))*+"""
CELL = re.compile(rf"<(?P<p>(?:\w+:)?)(?P<name>row|c|f)(?=[\s/>])(?P<attrs>{ATTRS})(?P<end>/?)>(?P<text>[^<]*+)"
                  rf"(?:(?P<close></(?P=p)f>)?\s*<(?P=p)v>(?P<v>[^<]*+))?")
STYLE = re.compile(r"""(?<=\ss=["'])\d+""")
COLUMN = re.compile(rf"<(?:\w+:)?col(?=\s){ATTRS}/?>")
WIDTH = re.compile(r"""(\s(?:width|defaultColWidth)=["'])(\d+(?:\.\d+)?)""")
FORMAT = re.compile(rf"<((?:\w+:)?sheetFormatPr)(?=[\s/>])({ATTRS})(/?)>")
COLOR = re.compile(rf"<((?:\w+:)?\w*[cC]olor\w*)(?=\s)({ATTRS})(/?)>")
FORMULA = re.compile(rf"(<((?:\w+:)?(?:f|formula|formula1|formula2|calculatedColumnFormula|totalsRowFormula))(?:\s{ATTRS})?>)([^<]+)(?=</\2>)")
SHEET_DATA = re.compile(rf"<(?:\w+:)?sheetData(?=[\s/>]){ATTRS}(/?)>")
END_DATA = re.compile(r"</(?:\w+:)?sheetData\s*>")
ROW = re.compile(r"<(?:\w+:)?row(?=[\s/>])")
DXF = re.compile(r"""(\s\w*[dD]xfId=["'])(\d+)""")

# Una fórmula, por piezas: textos, hojas con comillas y sin ellas, referencias a otro libro y nombres.
PIECES = re.compile(r"""(?P<text>"(?:[^"]|"")*")|'(?P<quoted>(?:[^']|'')*)'!|(?P<plain>(?:\[\d+\]|(?<!\]))[^\W\d][\w.]*(?::[^\W\d][\w.]*)?)!"""
                    r"""|\[(?P<book>\d+)\](?=!)|(?P<name>[^\W\d][\w.\\]*)(?P<inside>(?:\[(?:[^\[\]']|'.|\[(?:[^\[\]']|'.)*\])*\])?)(?P<call>\(?)""")
SIMPLE = re.compile(r"[^\W\d]\w*")
LIKE_A_CELL = re.compile(r"[A-Za-z]{1,3}\d+|[RrCcLlFf]\d*(?:[Cc]\d*)?")


def q(name: str) -> str:
    return f"{{{S}}}{name}"


def rel(name: str) -> str:
    return f"{{{R}}}{name}"


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf"""(?<![\w:]){name}\s*=\s*(?:"([^"]*)"|'([^']*)')""", attrs)
    return None if m is None else m[1] if m[1] is not None else m[2]


def _without(attrs: str, *names: str) -> str:
    return re.sub(rf"""\s(?:{"|".join(names)})\s*=\s*(?:"[^"]*"|'[^']*')""", "", attrs)


def _place(root, tag: str, order: tuple[str, ...]):
    """El hijo de `root` con ese nombre; si no está, se crea en su sitio."""
    e = root.find(q(tag))
    if e is None:
        e = etree.Element(q(tag))
        later = {q(n) for n in order[order.index(tag) + 1:]}
        root.insert(next((i for i, c in enumerate(root) if c.tag in later), len(root)), e)
    return e


@dataclass
class Maps:
    """Cómo se llama en el libro unido cada cosa del que entra."""
    sheets: dict[str, str] = field(default_factory=dict)  # en minúsculas → el nombre nuevo
    names: dict[str, str] = field(default_factory=dict)  # rangos con nombre y tablas
    books: dict[str, str] = field(default_factory=dict)  # [1] → [3], los otros libros a los que se hace referencia
    caches: dict[str, str] = field(default_factory=dict)
    tables: dict[str, int] = field(default_factory=dict)  # parte → número
    digit: float = 1  # cuánto hay que ensanchar las columnas
    default: float | None = None  # el ancho de las que no lo dicen
    xfs: list[int] = field(default_factory=list)
    dxfs: list[int] = field(default_factory=list)
    dates: set[int] = field(default_factory=set)
    strings: int = 0
    shift: int = 0
    rich: bool = True
    local: dict[str, set[str]] = field(default_factory=dict)  # parte → los nombres que solo valen en esa hoja
    color: Callable[[dict], dict] | None = None

    @property
    def formulas(self) -> bool:
        return bool(self.sheets or self.names or self.books)

    def formula(self, text: str) -> str:
        if not self.formulas:
            return text

        elsewhere = -1  # dónde acaba la última referencia a otro libro: el nombre que la sigue es de aquel

        def piece(m: re.Match) -> str:
            nonlocal elsewhere
            if m["book"] is not None or "[" in (m["quoted"] or m["plain"] or ""):
                elsewhere = m.end() + (m["book"] is not None)
            if m["quoted"] is not None:
                return self._sheet(m["quoted"].replace("''", "'"), m[0])
            if m["plain"] is not None:
                return self._sheet(m["plain"], m[0])
            if m["book"] is not None:
                return f"[{self.books.get(m['book'], m['book'])}]"
            if m["name"] is not None and not m["call"] and (new := self.names.get(m["name"].lower())):
                own = m.start() == elsewhere or (m.start() and text[m.start() - 1] == "!"
                                                 and any(m["name"].lower() in names for names in self.local.values()))
                return m[0] if own else new + m["inside"]
            return m[0]

        return PIECES.sub(piece, text)

    def _sheet(self, ref: str, whole: str) -> str:
        book = re.match(r"(.*)\[(\d+)\](.*)", ref, re.S)
        if book:
            if book[2] not in self.books:
                return whole
            return quoted(f"{book[1]}[{self.books[book[2]]}]{book[3]}") if whole[0] == "'" else f"[{self.books[book[2]]}]{book[3]}!"
        parts = ref.split(":")
        new = [self.sheets.get(p.lower(), p) for p in parts]
        return whole if new == parts else quoted(":".join(new))

    def location(self, text: str) -> str:
        """El destino de un enlace a otra parte del libro: «Hoja1!A1» o un nombre."""
        return self.names.get(text.lower()) or self.formula(text)


def quoted(name: str) -> str:
    """El nombre de una hoja como lo pide una fórmula, con su «!»."""
    plain = all(SIMPLE.fullmatch(p) and not LIKE_A_CELL.fullmatch(p) for p in name.split(":"))
    return f"{name}!" if plain else "'" + name.replace("'", "''") + "'!"


# --- Colores ----------------------------------------------------------------------------------------------------------


def _tinted(rgb: str, tint: float) -> str:
    """El color con la claridad que pide `tint` (ECMA-376, 18.8.19), que va de -1 a 1."""
    r, g, b = (int(rgb[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    light = light * (1 + tint) if tint < 0 else light * (1 - tint) + tint
    return "".join(f"{round(c * 255):02X}" for c in colorsys.hls_to_rgb(h, min(1, max(0, light)), s))


def _palette(styles) -> list[str]:
    own = [e.get("rgb", "00000000") for e in styles.iterfind(f"{q('colors')}/{q('indexedColors')}/{q('rgbColor')}")] if styles is not None else []
    return [c[-6:].upper() for c in own + list(COLOR_INDEX)[len(own):64]]


def _recolor(own: Theme, base: Theme, palette: list[str], ours: list[str]) -> Callable[[dict], dict] | None:
    """Función que escribe con su valor los colores que dependen del tema o de la paleta, si no son los del primer libro."""
    themed, indexed = own.colors != base.colors, palette != ours
    if not themed and not indexed:
        return None

    def change(attrs: dict) -> dict:
        value = None
        if themed and (attrs.get("theme") or "").isdigit() and int(attrs["theme"]) < len(THEME_ORDER):
            value = own.colors.get(THEME_ORDER[int(attrs["theme"])])
        elif indexed and (attrs.get("indexed") or "").isdigit() and int(attrs["indexed"]) < len(palette):
            value = palette[int(attrs["indexed"])]
        if not value or not re.fullmatch(r"[0-9A-Fa-f]{6}", value):
            return attrs
        try:
            tint = float(attrs.get("tint") or 0)
        except ValueError:
            tint = 0
        return {"rgb": "FF" + (_tinted(value, tint) if tint else value.upper())}

    return change


def _recolored(root, change: Callable[[dict], dict] | None) -> None:
    if change is None:
        return
    for e in root.iter(etree.Element):
        if "theme" in e.attrib or "indexed" in e.attrib:
            new = change(dict(e.attrib))
            if new != dict(e.attrib):
                e.attrib.clear()
                e.attrib.update(new)


def _default_width(digit: int) -> int:
    """Los píxeles de una columna sin ancho: ocho cifras y los márgenes, hasta el siguiente múltiplo de ocho."""
    return -(-(8 * digit + 5) // 8) * 8


def _digit(styles) -> int:
    """Lo que mide una cifra de la letra «Normal», en píxeles."""
    normal = next((e.get("xfId", "0") for e in styles.iterfind(f"{q('cellStyles')}/{q('cellStyle')}") if e.get("builtinId") == "0"), "0")
    try:
        xf = styles.findall(f"{q('cellStyleXfs')}/{q('xf')}")[int(normal)]
        font = styles.findall(f"{q('fonts')}/{q('font')}")[int(xf.get("fontId", "0"))]
        size, name = (e.get("val", "") if (e := font.find(q(tag))) is not None else "" for tag in ("sz", "name"))
        return max(1, round(float(size or 11) * 96 / 72 * DIGIT.get(name.lower(), 0.5)))
    except (IndexError, ValueError):
        return 7


# --- Estilos ----------------------------------------------------------------------------------------------------------


def _canon(e) -> bytes:
    e = etree.fromstring(etree.tostring(e, with_tail=False))
    for node in e.iter(etree.Element):
        node.tail = None
        if node.text and not node.text.strip():
            node.text = None
    return etree.tostring(e, method="c14n", exclusive=True)


# Lo mínimo de unos estilos: hay programas que hacen el libro sin ellos.
PLAIN = {"fonts": '<font><sz val="11"/><name val="Calibri"/></font>', "fills": "<fill><patternFill/></fill>", "borders": "<border/>",
         "cellStyleXfs": '<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>',
         "cellXfs": '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'}


class Styles:
    """Los estilos del libro unido: se añade lo que falta y lo que ya está se reutiliza."""

    def __init__(self, root):
        self.root = root
        self.known = {}
        for kind in ("fonts", "fills", "borders", "cellStyleXfs", "cellXfs", "dxfs"):
            section = _place(root, kind, STYLE_ORDER)
            self.known[kind] = {}
            for i, e in enumerate(e for e in section if isinstance(e.tag, str)):
                self.known[kind].setdefault(_canon(e), i)
        self.count = {kind: sum(isinstance(e.tag, str) for e in root.find(q(kind))) for kind in self.known}
        for kind, default in PLAIN.items():
            if not self.count[kind]:
                self.add(kind, _own(default))
        names = _place(root, "cellStyles", STYLE_ORDER)
        if not any(e.get("builtinId") == "0" for e in names):  # si no, «Normal» sería el del siguiente libro
            names.insert(0, _own('<cellStyle name="Normal" xfId="0" builtinId="0"/>'))
        for e in root.iterfind(f"{q('numFmts')}/{q('numFmt')}"):
            if not e.get("formatCode"):
                e.set("formatCode", "General")
        self.formats = {e.get("formatCode") or "General": e.get("numFmtId") for e in root.iterfind(f"{q('numFmts')}/{q('numFmt')}")}
        self.next_format = max([163, *(int(i) for i in self.formats.values() if (i or "").isdigit())]) + 1

    def add(self, kind: str, e) -> int:
        key = _canon(e)
        if key not in self.known[kind]:
            e.tail = None
            self.root.find(q(kind)).append(e)
            self.known[kind][key] = self.count[kind]
            self.count[kind] += 1
        return self.known[kind][key]

    def merge(self, other, change, fonts: bool) -> tuple[list[int], list[int], set[int]]:
        """Los números nuevos de los formatos de celda y de los condicionales, y qué formatos de celda enseñan fechas."""
        if other is None:
            other = _own(f"<styleSheet>{''.join(f'<{k}>{v}</{k}>' for k, v in PLAIN.items())}</styleSheet>")
        _recolored(other, change)
        if fonts:  # la letra ya va escrita; `scheme` la cambiaría por la del tema del primero
            for e in list(other.iter(q("scheme"))):
                e.getparent().remove(e)

        def section(kind: str) -> list:
            found = other.find(q(kind))
            return [e for e in found if isinstance(e.tag, str)] if found is not None else []

        maps = {f"{kind[:-1]}Id": [self.add(kind, e) for e in section(kind)] for kind in ("fonts", "fills", "borders")}
        codes = {e.get("numFmtId"): e.get("formatCode") or "General" for e in other.iterfind(f"{q('numFmts')}/{q('numFmt')}")}
        # Hay programas que cambian lo que significa un formato de los numerados: aquí el número ya no vale por sí solo.
        for number in {*self.formats.values()} - {*codes}:
            if (number or "").isdigit() and int(number) in BUILTIN_FORMATS:
                codes[number] = BUILTIN_FORMATS[int(number)]
        numbers = {}
        for number, code in codes.items():
            if code not in self.formats:
                e = etree.SubElement(_place(self.root, "numFmts", STYLE_ORDER), q("numFmt"))
                e.set("numFmtId", str(self.next_format))
                e.set("formatCode", code)
                self.formats[code] = str(self.next_format)
                self.next_format += 1
            numbers[number] = self.formats[code]

        def moved(xf, styles: dict[str, str] | None):
            for name, ids in maps.items():
                old = xf.get(name)
                if old is not None:
                    xf.set(name, str(ids[int(old)]) if old.isdigit() and int(old) < len(ids) else "0")
            if xf.get("numFmtId") in numbers:
                xf.set("numFmtId", numbers[xf.get("numFmtId")])
            if styles is not None:
                xf.set("xfId", styles.get(xf.get("xfId", "0"), "0"))
            return xf

        def named(e) -> tuple:
            """Los de serie se reconocen por su número: el nombre va en el idioma de cada Excel («Normal», «Обычный»)."""
            return ("de serie", e.get("builtinId"), e.get("iLevel")) if e.get("builtinId") else ("propio", (e.get("name") or "").lower())

        ours, taken = {}, set()
        for e in self.root.iterfind(f"{q('cellStyles')}/{q('cellStyle')}"):
            ours[named(e)] = e.get("xfId", "0")
            taken.add((e.get("name") or "").lower())
        bases, styles = section("cellStyleXfs"), {}
        for e in section("cellStyles"):
            i, name = e.get("xfId", "0"), named(e)
            if name not in ours and (e.get("name") or "").lower() not in taken and i.isdigit() and int(i) < len(bases):
                # Sin compartir: dos estilos con el mismo aspecto son dos estilos.
                self.root.find(q("cellStyleXfs")).append(moved(etree.fromstring(etree.tostring(bases[int(i)], with_tail=False)), None))
                e.set("xfId", str(self.count["cellStyleXfs"]))
                self.count["cellStyleXfs"] += 1
                e.tail = None
                _place(self.root, "cellStyles", STYLE_ORDER).append(e)
                ours[name] = e.get("xfId")
                taken.add((e.get("name") or "").lower())
            styles[i] = ours.get(name, "0")
        dates, xfs = set(), []
        for i, xf in enumerate(section("cellXfs")):
            number = xf.get("numFmtId", "0")
            code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", codes.get(number) or "")
            if re.search(r"[dmyhs]", code.replace("General", ""), re.I) or (number.isdigit() and number not in codes and int(number) in BUILTIN_DATES):
                dates.add(i)
            xfs.append(self.add("cellXfs", moved(xf, styles)))
        dxfs = [self.add("dxfs", e) for e in section("dxfs")]
        mine = _place(self.root, "tableStyles", STYLE_ORDER)
        have = {e.get("name") for e in mine}
        for e in section("tableStyles"):
            if e.get("name") not in have:
                for part in e:
                    if (i := part.get("dxfId") or "").isdigit() and int(i) < len(dxfs):
                        part.set("dxfId", str(dxfs[int(i)]))
                e.tail = None
                mine.append(e)
        return xfs, dxfs, dates

    def written(self) -> bytes:
        for e in self.root:
            if e.get("count") is not None:
                e.set("count", str(sum(isinstance(c.tag, str) for c in e)))
        if (dxfs := self.root.find(q("dxfs"))) is not None and not len(dxfs):
            dxfs.set("count", "0")
        return written(self.root)


def _own(xml: str):
    """Un elemento escrito sin espacio de nombres, con el de las hojas."""
    e = etree.fromstring(xml)
    for node in e.iter(etree.Element):
        node.tag = q(node.tag)
    return e


# --- Libros -----------------------------------------------------------------------------------------------------------


@dataclass
class Sheet:
    name: str
    part: str
    kind: str
    type: str
    state: str | None


class Book(Package):
    touched = ("styles", "theme")

    def opened(self) -> None:
        if self.document.tag != q("workbook"):
            raise ValueError("no es un libro")
        self.theme = theme_of(self)
        self.sheets: list[Sheet] = []
        for e in self.document.iterfind(f"{q('sheets')}/{q('sheet')}"):
            r = self.rels.get(e.get(rel("id"), ""))
            if r and r.target in self.names and not r.external:
                self.sheets.append(Sheet(e.get("name", ""), r.target, r.kind, r.type, e.get("state")))
        if not self.sheets:
            raise ValueError("sin hojas")
        pr = self.document.find(q("workbookPr"))
        self.date1904 = pr is not None and pr.get("date1904") in ("1", "true")
        self.tables = {}
        for sheet in self.sheets:
            for r in self.relations(sheet.part).values():
                if r.kind == "table" and r.target in self.names:
                    self.tables[r.target] = parse(self.zf.read(r.target)).get("displayName") or ""
        self.caches = {}
        for e in self.document.iterfind(f"{q('pivotCaches')}/{q('pivotCache')}"):
            r = self.rels.get(e.get(rel("id"), ""))
            if r and r.target in self.names:
                source = parse(self.zf.read(r.target)).find(q("cacheSource"))
                if source is not None and source.get("type") == "worksheet":  # las de otras fuentes necesitan una conexión que no se lleva
                    self.caches[r.target] = e.get("cacheId", "")

    def names_of(self) -> list:
        return self.document.findall(f"{q('definedNames')}/{q('definedName')}")


def _text_of(zf, part: str) -> io.TextIOWrapper:
    with zf.open(part) as data:
        start = data.read(4)
    encoding = "utf-16" if start[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    return io.TextIOWrapper(zf.open(part), encoding=encoding, errors="replace", newline="")


def _pieces(stream) -> Iterator[tuple[str, str]]:
    """La hoja por trozos: lo de antes de las celdas, filas enteras y lo de después."""
    text = ""
    while (data := SHEET_DATA.search(text)) is None:
        more = stream.read(CHUNK)
        if not more:
            yield "tail", text  # una hoja de gráfico no tiene celdas
            return
        text += more
    yield "head", text[: data.end()]
    text = text[data.end():]
    if not data[1]:
        while (end := END_DATA.search(text)) is None:
            starts = [m.start() for m in ROW.finditer(text)]
            if starts and starts[-1]:
                yield "rows", text[: starts[-1]]
                text = text[starts[-1]:]
            more = stream.read(CHUNK)
            if not more:
                raise ToolError(ErrorCode.CORRUPT_FILE, "xlsx")
            text += more
        yield "rows", text[: end.start()]
        text = text[end.start():]
    yield "tail", text + stream.read()


class Strings:
    """Los textos compartidos de todos los libros, uno detrás de otro en un archivo: en un libro grande no caben en memoria."""

    def __init__(self, path: Path):
        self.path, self.count = path, 0
        self.out = path.open("wb")
        self.out.write(f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<sst xmlns="{S}">'.encode())

    def add(self, book: Book, change: Callable[[dict], dict] | None) -> int:
        """Los de un libro. Devuelve el número del primero."""
        part = next((r.target for r in book.rels.values() if r.kind == "sharedStrings" and r.target in book.names), None)
        first = self.count
        if part is None:
            return first
        own = f' xmlns="{S}"'.encode()
        try:
            with book.zf.open(part) as data:
                for _, e in etree.iterparse(data, tag=q("si"), resolve_entities=False, no_network=True, huge_tree=False):
                    if self.count == first and e.getroottree().docinfo.internalDTD is not None:
                        raise ValueError("con DTD")
                    _recolored(e, change)
                    self.out.write(etree.tostring(e, with_tail=False).replace(own, b"", 1))
                    self.count += 1
                    e.clear()
                    while e.getprevious() is not None:
                        del e.getparent()[0]
        except (ValueError, etree.XMLSyntaxError) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", book.name)) from exc
        return first

    def close(self) -> Path:
        self.out.write(b"</sst>")
        self.out.close()
        return self.path


class Books(Bundle):
    def __init__(self, first: Book, work: Path):
        super().__init__(first)
        self.work = work
        self.theme = first.theme
        self.maps: dict[int, Maps] = {}
        self.taken: set[str] = set()
        found = first.part("styles")
        if found is None:
            found = (self._new("styles"), etree.Element(q("styleSheet"), nsmap={None: S}))
        self.styles_part, root = found
        self.palette, self.digit = _palette(root), _digit(root)
        self.styles = Styles(root)
        self.strings = Strings(work / "textos.xml")
        self.strings.add(first, None)
        self.sheets = first.document.find(q("sheets"))
        self.names = {(e.get("name") or "").lower() for e in first.names_of()} | {n.lower() for n in first.tables.values()}
        self.table_id = max([0, *(self._table_id(first, p) for p in first.tables)])
        self.positions = len(self.sheets)

    @staticmethod
    def _table_id(book: Book, part: str) -> int:
        i = parse(book.zf.read(part)).get("id") or ""
        return int(i) if i.isdigit() else 0

    def _new(self, kind: str) -> str:
        """Una parte del libro que el primero no tenía."""
        folder = self.base.main.rsplit("/", 1)[0] if "/" in self.base.main else ""
        part = f"{folder}/{kind}.xml".lstrip("/")
        self.used_names.add(part.lower())
        self.types[part] = f"{SML}.{kind}+xml"
        self.add_rel(self.base.main, Rel(kind, f"{R}/{kind}", part, False))
        return part

    # --- Nombres ---

    def sheet_name(self, name: str) -> str:
        base = re.sub(r"[\[\]:*?/\\]", "_", name).strip("'").strip()[:NAME_LENGTH] or "Hoja"
        new, n = base, 2
        while new.lower() in self.taken:
            tail = f" ({n})"
            new, n = base[: NAME_LENGTH - len(tail)].rstrip() + tail, n + 1
        self.taken.add(new.lower())
        return new

    def _free(self, name: str) -> str:
        new, n = name, 2
        while new.lower() in self.names:
            new, n = f"{name}_{n}", n + 1
        self.names.add(new.lower())
        return new

    def _rename(self, book: Book, m: Maps) -> list[str]:
        """Los nombres de las hojas de un libro en el unido."""
        new = []
        for sheet in book.sheets:
            alone = len(book.sheets) == 1 and GENERIC.fullmatch(sheet.name.strip())
            name = self.sheet_name(Path(book.name).stem if alone else sheet.name)
            if name != sheet.name:
                m.sheets[sheet.name.lower()] = name
            new.append(name)
        return new

    # --- Contenido ---

    def _colors(self, text: str, m: Maps) -> str:
        if m.color is None:
            return text

        def one(found: re.Match) -> str:
            attrs = {k: _attr(found[2], k) for k in ("theme", "indexed", "rgb", "tint", "auto") if _attr(found[2], k) is not None}
            new = m.color(attrs)
            return found[0] if new == attrs else f'<{found[1]} rgb="{new["rgb"]}"{found[3]}>'

        return COLOR.sub(one, text)

    def _rest(self, text: str, m: Maps) -> str:
        """Lo que no son celdas: formatos condicionales, validaciones, enlaces, minigráficos."""
        if m.formulas:
            text = FORMULA.sub(lambda f: f[1] + escape(m.formula(unescape(f[3], ENTITIES))), text)
            text = re.sub(r"""(\slocation=)("[^"]*"|'[^']*')""", lambda f: f'{f[1]}"{escape(m.location(unescape(f[2][1:-1], ENTITIES)), QUOTES)}"', text)
        if m.dxfs:
            text = DXF.sub(lambda f: f"{f[1]}{m.dxfs[int(f[2])] if int(f[2]) < len(m.dxfs) else 0}", text)
        return self._colors(text, m)

    def _sheet(self, book: Book, part: str, m: Maps, first: bool) -> Path:
        out = self.work / f"hoja-{len(self.changed)}-{abs(hash((book.name, part)))}.xml"
        plain = m.xfs[0] if m.xfs else 0
        moves = m.xfs != list(range(len(m.xfs)))

        def style(attrs: str, empty: int) -> str:
            found = STYLE.search(attrs)
            if found is None:
                return f'{attrs} s="{empty}"' if empty else attrs
            old = int(found[0])
            return f"{attrs[: found.start()]}{m.xfs[old] if old < len(m.xfs) else 0}{attrs[found.end():]}"

        kind, dated = "n", False  # de la celda en la que se está: el valor puede venir detrás de su fórmula

        def cell(c: re.Match) -> str:
            nonlocal kind, dated
            name, attrs, value, text = c["name"], c["attrs"], c["v"], c["text"]
            if name == "c":
                kind, found = _attr(attrs, "t") or "n", STYLE.search(attrs)
                dated = found is not None and int(found[0]) in m.dates
                if not m.rich:
                    attrs = _without(attrs, "cm", "vm")
            if name == "f":
                if text and m.formulas:
                    text = escape(m.formula(unescape(text, ENTITIES)))
            elif moves:
                attrs = style(attrs, plain if name == "c" else 0)
            start = f"<{c['p']}{name}{attrs}{c['end']}>{text}"
            if value is None:
                return start
            if kind == "s" and m.strings and value.strip().isdigit():
                value = str(int(value) + m.strings)
            elif kind == "n" and m.shift and dated:
                try:
                    value = repr(float(value) + m.shift).removesuffix(".0")
                except ValueError:
                    pass
            return f"{start}{c['close'] or ''}<{c['p']}v>{value}"

        def column(c: re.Match) -> str:
            text = re.sub(r"""(?<=\sstyle=["'])\d+""", lambda s: str(m.xfs[int(s[0])] if int(s[0]) < len(m.xfs) else 0), c[0])
            return WIDTH.sub(lambda w: f"{w[1]}{float(w[2]) * m.digit:.8g}", text) if m.digit != 1 else text

        def sizes(c: re.Match) -> str:
            attrs = WIDTH.sub(lambda w: f"{w[1]}{float(w[2]) * m.digit:.8g}", c[2])
            return f"<{c[1]}{attrs if _attr(attrs, 'defaultColWidth') else f'{attrs.rstrip()} defaultColWidth={chr(34)}{m.default:.8g}{chr(34)}'}{c[3]}>"

        with _text_of(book.zf, part) as source, out.open("w", encoding="utf-8", newline="") as sink:
            for n, (where, text) in enumerate(_pieces(source)):
                if not n:
                    text = re.sub(r"^\s*<\?xml[^>]*\?>", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', text)
                if where == "rows":
                    sink.write(self._colors(CELL.sub(cell, text), m))
                    continue
                if not first:
                    # Con varias hojas marcadas, Excel escribe en todas a la vez.
                    text = re.sub(r"""\s(?:tabSelected|codeName)\s*=\s*(?:"[^"]*"|'[^']*')""", "", text)
                    text = re.sub(r"<((?:\w+:)?customSheetViews)\b.*?</\1>", "", text, flags=re.S)
                    text = re.sub(r"<((?:\w+:)?ext)\b(?:(?!</\1>).)*?<\w+:(?:slicerList|timelineRefs)\b.*?</\1>", "", text, flags=re.S)
                    text = re.sub(r"<(?:\w+:)?extLst\s*(?:/>|>\s*</(?:\w+:)?extLst>)", "", text)
                if where == "head" and (moves or m.digit != 1):
                    text = COLUMN.sub(column, text)
                if where == "head" and m.default:
                    text = FORMAT.sub(sizes, text)
                sink.write(self._rest(text, m))
        return out

    def outside(self, pkg: Book, target: str) -> str:
        m = self.maps[id(pkg)]
        return "#" + m.location(target[1:]) if target.startswith("#") else target

    def wanted(self, pkg: Book, part: str, r: Rel) -> bool:
        if r.kind in SLICERS:
            return False
        if r.kind == "pivotTable":  # sin su caché queda como celdas normales, con los mismos números
            return any(c.target in pkg.caches for c in pkg.relations(r.target).values())
        return True

    def edited(self, pkg: Book, part: str, kind: str) -> bytes | Path | None:
        return self._edited(pkg, part, kind, self.maps[id(pkg)], False)

    def _edited(self, pkg: Book, part: str, kind: str, m: Maps, first: bool) -> bytes | Path | None:
        if kind.endswith(("spreadsheetml.worksheet+xml", "spreadsheetml.chartsheet+xml", "spreadsheetml.dialogsheet+xml")):
            own = m.local.get(part, set())
            return self._sheet(pkg, part, replace(m, names={k: v for k, v in m.names.items() if k not in own}) if own else m, first)
        if not kind.endswith("+xml") and not part.endswith(".xml"):
            return None
        if kind.endswith("spreadsheetml.table+xml"):
            return self._table(pkg, part, m)
        if kind.endswith(("spreadsheetml.pivotTable+xml", "spreadsheetml.pivotCacheDefinition+xml", "spreadsheetml.comments+xml")):
            root = parse(pkg.zf.read(part))
            if kind.endswith("pivotTable+xml"):
                root.set("cacheId", m.caches.get(root.get("cacheId", ""), root.get("cacheId", "0")))
                for e in root.iter(etree.Element):
                    if (i := e.get("dxfId") or "").isdigit() and m.dxfs:
                        e.set("dxfId", str(m.dxfs[int(i)] if int(i) < len(m.dxfs) else 0))
            for e in root.iter(q("worksheetSource")):
                if new := m.sheets.get((e.get("sheet") or "").lower()):
                    e.set("sheet", new)
                if new := m.names.get((e.get("name") or "").lower()):
                    e.set("name", new)
            _recolored(root, m.color)
            return written(root)
        if "drawingml" in kind or "ms-office.drawingml" in kind or kind.endswith("ms-office.chartex+xml"):
            if not m.formulas and pkg.theme == self.theme and first:
                return None
            root = parse(pkg.zf.read(part))
            if not first and kind.endswith("drawingml.chart+xml") and pkg.from_2007:
                spell_out_chart(root)
            untheme_drawing(root, pkg.theme, self.theme)
            for e in root.iter(etree.Element):
                if etree.QName(e).localname == "f" and e.text:
                    e.text = m.formula(e.text)
                if e.get("textlink"):
                    e.set("textlink", m.formula(e.get("textlink")))
            if not first:
                self._no_slicers(root)
            return written(root)
        return None

    @staticmethod
    def _no_slicers(root) -> None:
        for e in list(root):
            if any(isinstance(n.tag, str) and etree.QName(n).localname in ("slicer", "timeslicer") for n in e.iter()):
                root.remove(e)

    def _table(self, book: Book, part: str, m: Maps) -> bytes:
        root = parse(book.zf.read(part))
        if part in m.tables:
            root.set("id", str(m.tables[part]))
            for name in ("name", "displayName"):
                if new := m.names.get((root.get(name) or "").lower()):
                    root.set(name, new)
            if root.get("tableType") == "queryTable":
                for name in ("tableType", "connectionId"):
                    root.attrib.pop(name, None)
                for e in root.iter(q("tableColumn")):
                    e.attrib.pop("queryTableFieldId", None)
        for e in root.iter(etree.Element):
            for name, value in e.attrib.items():
                if name.lower().endswith("dxfid") and value.isdigit() and m.dxfs:
                    e.set(name, str(m.dxfs[int(value)] if int(value) < len(m.dxfs) else 0))
            if e.tag in (q("calculatedColumnFormula"), q("totalsRowFormula")) and e.text:
                e.text = m.formula(e.text)
        return written(root)

    # --- Montaje ---

    def _first(self) -> None:
        """El primero solo se toca si cambia el nombre de su hoja («Hoja1» → «enero»)."""
        book, m = self.base, Maps()
        self._rename(book, m)
        # Excel la rehace; con una hoja más, la que hay ya no vale.
        self.dropped |= {r.target for r in book.rels.values() if r.kind == "calcChain"}
        self.rels[book.main] = {i: r for i, r in self.rels[book.main].items() if r.kind != "calcChain"}
        for e in self.sheets:
            e.set("name", m.sheets.get((e.get("name") or "").lower(), e.get("name") or ""))
        if not m.sheets:
            return
        for part in sorted(book.names):
            data = self._edited(book, part, book.type_of(part), m, True)
            if data is not None:
                self.changed[part] = data
            rels = book.relations(part) if part != book.main else {}
            if any(r.target.startswith("#") for r in rels.values()):
                self.rels[part] = {i: replace(r, target="#" + m.location(r.target[1:])) if r.target.startswith("#") else r for i, r in rels.items()}
        for e in book.names_of():
            e.text = m.formula(e.text or "")

    def add(self, book: Book, k: int) -> None:
        m = self.maps[id(book)] = Maps()
        workbook, done = self.base.document, {}
        names = self._rename(book, m)
        if not any(r.kind == "theme" for r in self.rels[self.base.main].values()):
            # Sin tema, las formas y los gráficos de este se quedarían sin colores ni relleno.
            if r := next((r for r in book.rels.values() if r.kind == "theme" and r.target in book.names), None):
                self.add_rel(self.base.main, Rel(r.kind, r.type, self.copy(book, r.target, k, done), False))
                self.theme = book.theme
        root = book.root("styles")
        if root is not None and (digit := _digit(root)) != self.digit:
            m.digit, m.default = digit / self.digit, _default_width(digit) / self.digit
        m.color = _recolor(book.theme, self.theme, _palette(root), self.palette)
        m.xfs, m.dxfs, m.dates = self.styles.merge(root, m.color, book.theme.fonts != self.theme.fonts)
        m.shift = DATE_SHIFT * (book.date1904 - self.base.date1904)
        m.strings = self.strings.add(book, m.color)
        for e in book.names_of():
            name, local = e.get("name") or "", e.get("localSheetId") or ""
            if local.isdigit() and int(local) < len(book.sheets):
                m.local.setdefault(book.sheets[int(local)].part, set()).add(name.lower())
            if not local and not name.lower().startswith(("_xlnm.", "_xlfn.")) and (new := self._free(name)) != name:
                m.names[name.lower()] = new
        for part, name in book.tables.items():
            self.table_id += 1
            m.tables[part] = self.table_id
            if (new := self._free(name)) != name:
                m.names[name.lower()] = new
        self._add_books(book, k, m, done)
        self._add_rich(book, k, m, done)
        first_cache = max([0, *(int(e.get("cacheId") or 0) for e in workbook.iterfind(f"{q('pivotCaches')}/{q('pivotCache')}"))])
        m.caches = {old: str(first_cache + n) for n, old in enumerate(book.caches.values(), 1)}
        ids = [int(e.get("sheetId") or 0) for e in self.sheets]
        for sheet, name in zip(book.sheets, names, strict=True):
            e = etree.SubElement(self.sheets, q("sheet"))
            e.set("name", name)
            e.set("sheetId", str(max(ids) + 1))
            ids.append(max(ids) + 1)
            if sheet.state:
                e.set("state", sheet.state)
            e.set(rel("id"), self.add_rel(self.base.main, Rel(sheet.kind, sheet.type, self.copy(book, sheet.part, k, done), False)))
        for part, old in book.caches.items():
            if part in done:
                e = etree.SubElement(_place(workbook, "pivotCaches", BOOK_ORDER), q("pivotCache"))
                e.set("cacheId", m.caches[old])
                kind = next(r for r in book.rels.values() if r.target == part)
                e.set(rel("id"), self.add_rel(self.base.main, Rel(kind.kind, kind.type, done[part], False)))
        self._add_names(book, m)
        self.positions += len(names)

    def _add_names(self, book: Book, m: Maps) -> None:
        ours = None
        for e in book.names_of():
            local, name = e.get("localSheetId"), e.get("name") or ""
            if local is None and name.lower().startswith("_xlfn."):
                continue
            if ours is None:
                ours = _place(self.base.document, "definedNames", BOOK_ORDER)
            new = etree.SubElement(ours, q("definedName"))
            new.attrib.update(e.attrib)
            new.text = m.formula(e.text or "")
            if local is None:
                new.set("name", m.names.get(name.lower(), name))
            elif local.isdigit():
                new.set("localSheetId", str(int(local) + self.positions))

    def _add_books(self, book: Book, k: int, m: Maps, done: dict[str, str]) -> None:
        """Los otros libros a los que hacen referencia las fórmulas, como «[1]Hoja1!A1»."""
        for n, e in enumerate(book.document.iterfind(f"{q('externalReferences')}/{q('externalReference')}"), 1):
            r = book.rels.get(e.get(rel("id"), ""))
            if r is None or r.target not in book.names:
                continue
            ours = _place(self.base.document, "externalReferences", BOOK_ORDER)
            new = etree.SubElement(ours, q("externalReference"))
            new.set(rel("id"), self.add_rel(self.base.main, Rel(r.kind, r.type, self.copy(book, r.target, k, done), False)))
            if len(ours) != n:
                m.books[str(n)] = str(len(ours))

    def _add_rich(self, book: Book, k: int, m: Maps, done: dict[str, str]) -> None:
        """Las personas de los comentarios y lo que necesitan las matrices dinámicas y las imágenes en celdas."""
        ours = {r.kind: r.target for r in self.rels[self.base.main].values()}
        theirs = [r for r in book.rels.values() if r.target in book.names]
        rich = [r for r in theirs if r.kind in RICH]
        if rich and not RICH & set(ours):
            for r in rich:
                self.add_rel(self.base.main, Rel(r.kind, r.type, self.copy(book, r.target, k, done), False))
        elif rich:
            same = all(r.kind in ours and ours[r.kind] in self.base.names and self.base.zf.read(ours[r.kind]) == book.zf.read(r.target) for r in rich)
            m.rich = same
        for r in theirs:
            if r.kind != "person":
                continue
            if "person" not in ours:
                self.add_rel(self.base.main, Rel(r.kind, r.type, self.copy(book, r.target, k, done), False))
                continue
            data = self.changed.get(ours["person"]) or (self.base.zf.read(ours["person"]) if ours["person"] in self.base.names else None)
            if isinstance(data, bytes):
                people = parse(data)
                known = {e.get("id") for e in people}
                people.extend([e for e in parse(book.zf.read(r.target)) if e.get("id") not in known])
                self.changed[ours["person"]] = written(people)

    def merge(self, others: list[Book], report: Callable[[int], None] = lambda k: None) -> None:
        self._first()
        for k, book in enumerate(others, 2):
            self.add(book, k)
            report(k)
        self.changed[self.styles_part] = self.styles.written()
        strings = self.strings.close()
        if self.strings.count:
            part = next((r.target for r in self.base.rels.values() if r.kind == "sharedStrings" and r.target in self.base.names), None)
            self.changed[part or self._new("sharedStrings")] = strings
        # Los resultados que faltan (openpyxl no los guarda) y las fechas corridas los pone Excel al abrirlo.
        _place(self.base.document, "calcPr", BOOK_ORDER).set("fullCalcOnLoad", "1")
        self.changed[self.base.main] = written(self.base.document)
        if "docProps/app.xml" in self.base.names:  # lleva la lista de hojas, que ya no es esa
            data = self.base.zf.read("docProps/app.xml").decode("utf-8", "replace")
            self.changed["docProps/app.xml"] = re.sub(r"<(HeadingPairs|TitlesOfParts)>.*?</\1>", "", data, flags=re.S).encode()


ENTITIES = {"&quot;": '"', "&apos;": "'", "&#39;": "'", "&#34;": '"'}
QUOTES = {'"': "&quot;"}
