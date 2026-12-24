"""Retoques de un ODS antes de dárselo al LibreOffice de Gotenberg; los mismos que a un libro de Excel (preparar.py).

1. **Los números, en el idioma del documento.** LibreOffice no escribe el país en los formatos que son los del ordenador de
   quien guardó la hoja, y el de Gotenberg arranca en inglés de EE. UU.: el 5 de diciembre salía «12/05/2026» y 1.234,50 €,
   «1,234.50 €». El documento sí dice su idioma (`fo:language`), y es el que se pone en cada formato.
2. **Todas las columnas en el ancho de la página**, si la hoja no trae su propia escala ni saltos de columna.
3. **Los títulos de columna en todas las páginas**: las filas inmovilizadas o el encabezado de su única tabla.

Como en preparar.py, el XML se cambia como texto, cada búsqueda lo recorre un número fijo de veces, y lo que no se entiende se
queda como estaba.
"""
from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path

from billiard.exceptions import SoftTimeLimitExceeded

from tools.office.preparar import MAX_PART, MAX_SCAN, MAX_TITLE_ROWS, MAX_TITLE_WIDTH, Titles, _attr, _column, _rewrite, _tag, _text, _with_attr, page_fit

log = logging.getLogger("worker")

A4_PT = (595.3, 841.9)
MARGIN = 56.7  # 2 cm, el de LibreOffice si no se dice otro
UNITS = {"cm": 72 / 2.54, "mm": 72 / 25.4, "in": 72.0, "pt": 1.0, "pc": 12.0, "px": 0.75}
DEFAULT_COLUMN = 64.0  # 2,258 cm
FROZEN = "2"
AUTO = "ConversorGeneral"


def _points(value: str | None) -> float | None:
    m = re.fullmatch(r"(\d{1,6}(?:\.\d{1,6})?)(cm|mm|in|pt|pc|px)", value or "")
    return float(m[1]) * UNITS[m[2]] if m else None


def _whole(tag: str) -> re.Pattern[str]:
    """Un elemento que no se anida, con lo que lleva dentro."""
    return re.compile(rf"<{tag}(?P<attrs>\s[^<>]*)(?:/>|(?<!/)>(?P<body>(?:(?!</?{tag}[\s>]).)*+)</{tag}>)", re.S)


# --- Formatos ------------------------------------------------------------------------------------------------------

DATA_STYLE = re.compile(r"<number:(number|currency|percentage|date|time|boolean)-style(\s[^<>]*?)?(/?)>")


def language(styles: str, locale: str) -> tuple[str, str] | None:
    """Idioma y país del documento; si no dice ninguno, los de la página en español."""
    m = re.search(r"<style:default-style\s[^<>]*style:family=\"table-cell\"", styles)
    end = styles.find("</style:default-style>", m.end()) if m else -1
    found = re.search(r"<style:text-properties\s[^<>]*>", styles[m.end(): end]) if m and end > 0 else None
    code, country = (_attr(found[0], f"fo:{name}") for name in ("language", "country")) if found else (None, None)
    if code and country and re.fullmatch(r"[a-z]{2,3}", code) and re.fullmatch(r"[A-Z]{2}", country) and code not in ("zxx", "und"):
        return code, country
    return ("es", "ES") if locale == "es" else None


def localize(xml: str, where: tuple[str, str]) -> str:
    """Los formatos de número que no dicen su país, con el del documento."""
    def add(m: re.Match[str]) -> str:
        attrs = m[2] or ""
        if "number:language" in attrs:
            return m[0]
        return f'<number:{m[1]}-style{attrs} number:language="{where[0]}" number:country="{where[1]}"{m[3]}>'

    return DATA_STYLE.sub(add, xml)


def _general(styles: str, where: tuple[str, str]) -> str:
    """El formato «General» no se escribe en ningún sitio: se le pone al estilo del que cuelgan todas las celdas."""
    default = re.search(r'<style:style\s(?=[^<>]*style:name="Default")(?=[^<>]*style:family="table-cell")[^<>]*?(?=/?>)', styles)
    at = re.search(r"<office:styles(?:\s[^<>]*)?(?<!/)>", styles)
    if default is None or at is None or "style:data-style-name" in default[0] or default.start() < at.end():
        return styles
    new = (f'<number:number-style style:name="{AUTO}" number:language="{where[0]}" number:country="{where[1]}">'
           '<number:number number:min-integer-digits="1"/></number:number-style>')
    return styles[: at.end()] + new + styles[at.end(): default.end()] + f' style:data-style-name="{AUTO}"' + styles[default.end():]


# --- Página --------------------------------------------------------------------------------------------------------


@dataclass
class Table:
    """Una hoja: dónde está en `content.xml` y lo que hace falta para imprimirla."""
    name: str
    attrs: str
    start: int
    head_end: int
    rows_at: int
    end: int
    columns: list[tuple[re.Match[str], int, float, bool]] = field(default_factory=list)  # etiqueta, cuántas, ancho, salto delante

    def span(self, first: int, last: int) -> float:
        total, at = 0.0, 1
        for _, count, width, _ in self.columns:
            total += width * max(0, min(last, at + count - 1) - max(first, at) + 1)
            at += count
        return total + max(0, last - max(first, at) + 1) * DEFAULT_COLUMN

    def breaks(self, last: int) -> bool:
        at = 1
        for _, count, _, broken in self.columns:
            if broken and at + count - 1 > 1 and at <= last:
                return True
            at += count
        return False


COLUMN = re.compile(r"<table:table-column(\s[^<>]*?)?/?>")
ROW = re.compile(r"<table:table-row(\s[^<>]*?)?(/?)>")
CELL = re.compile(r"<table:(table-row|table-cell|covered-table-cell)(?=[\s/>])([^<>]*?)(/?)>")


def _tables(content: str) -> list[Table]:
    widths = {}
    for m in _whole("style:style").finditer(content):
        if 'style:family="table-column"' in m["attrs"] and (props := re.search(r"<style:table-column-properties(\s[^<>]*)>", m["body"] or "")):
            widths[_attr(m["attrs"], "style:name")] = (_points(_attr(props[1], "style:column-width")), _attr(props[1], "fo:break-before") == "page")
    out = []
    body = content.find("<office:spreadsheet")
    for m in re.finditer(r"<table:table(\s[^<>]*)(?<!/)>", content):
        end = content.find("</table:table>", m.end())
        row = ROW.search(content, m.end(), max(end, m.end()))
        if m.start() < body or end < 0 or row is None or (out and m.start() < out[-1].end):
            continue
        table = Table(unescape(_attr(m[1], "table:name") or ""), m[1], m.start(), m.end(), row.start(), end)
        for col in COLUMN.finditer(content, m.end(), row.start()):
            attrs = col[1] or ""
            width, broken = widths.get(_attr(attrs, "table:style-name"), (None, False))
            hidden = (_attr(attrs, "table:visibility") or "visible") != "visible"
            count = min(int(_attr(attrs, "table:number-columns-repeated") or 1), 1 << 20)
            table.columns.append((col, count, 0.0 if hidden else width or DEFAULT_COLUMN, broken))
        out.append(table)
    return out


def _last_column(content: str, table: Table) -> int:
    """La última columna con algo escrito, o hasta la que llega un gráfico."""
    last = at = 0
    for m in CELL.finditer(content, table.rows_at, table.end):
        if m[1] == "table-row":
            at = 0
            continue
        at += int(_attr(m[2], "table:number-columns-repeated") or 1) if "columns-repeated" in m[2] else 1
        if not m[3]:
            last = max(last, at)
    ends = {m[1] for m in re.finditer(r"table:end-cell-address=\"[^\"]*?\.\$?([A-Z]{1,3})\$?\d{1,7}\"", content[table.head_end: table.end])}
    return max([last, *map(_column, ends)])


def _frozen(settings: str) -> dict[str, Titles]:
    """Lo inmovilizado de cada hoja, si el documento guarda cómo se estaba viendo."""
    out = {}
    for m in re.finditer(r"<config:config-item-map-entry\s[^<>]*config:name=\"([^\"]*)\"[^<>]*(?<!/)>((?:(?!</?config:config-item-map-entry[\s>]).)*+)", settings, re.S):
        values = dict(re.findall(r"<config:config-item\s[^<>]*?config:name=\"((?:Horizontal|Vertical)Split(?:Mode|Position))\"[^<>]*>(\d{1,6})<", m[2]))
        across, down = (int(values.get(f"{way}SplitPosition", 0)) if values.get(f"{way}SplitMode") == FROZEN else 0 for way in ("Horizontal", "Vertical"))
        first = 1 if down <= MAX_TITLE_ROWS else down
        out.setdefault(unescape(m[1]), Titles((first, down) if 0 < down < 1000 else None, (1, across) if 0 < across < 100 else None))
    return out


RANGE = re.compile(r"\.\$?([A-Z]{1,3})\$?(\d{1,7}):[^:]*?\.\$?([A-Z]{1,3})\$?(\d{1,7})$")


def _headed(content: str) -> dict[str, list[re.Match[str] | None]]:
    """Las tablas con encabezado de cada hoja (en Calc, los intervalos con filtro automático o con nombre)."""
    out: dict[str, list[re.Match[str] | None]] = {}
    for m in re.finditer(r"<table:database-range(\s[^<>]*)>", content):
        address = unescape(_attr(m[1], "table:target-range-address") or "")
        if _attr(m[1], "table:contains-header") != "false":
            out.setdefault(address.rpartition(":")[0].rpartition(".")[0].strip("$'").replace("''", "'"), []).append(RANGE.search(address))
    return out


def _titles(table: Table, frozen: Titles, ranges: list[re.Match[str] | None]) -> Titles:
    """Qué repetir en cada página de la hoja (el mismo criterio que `sheet_titles` con un libro de Excel)."""
    found = Titles(frozen.rows, frozen.columns)
    if len(ranges) == 1 and ranges[0]:
        left, top = _column(ranges[0][1]), int(ranges[0][2])
        found.rows = found.rows or (top, top)
        found.columns = found.columns or ((1, 1) if left == 1 else None)
    if found.columns and table.span(*found.columns) > MAX_TITLE_WIDTH:
        found.columns = None
    return found


def _header_rows(content: str, table: Table, rows: tuple[int, int]) -> list[tuple[int, int, str]]:
    """Los cambios que meten esas filas en `table:table-header-rows`; ninguno si no se pueden separar de las demás."""
    if "<table:table-header-rows" in content[table.head_end: table.end]:
        return []
    at, start = 1, None
    for m in ROW.finditer(content, table.rows_at, table.end):
        if at == rows[0]:
            start = m.start()
        elif at > rows[0] and start is None:
            return []
        at += int(_attr(m[1] or "", "table:number-rows-repeated") or 1)
        if at > rows[1]:
            end = m.end() if m[2] else content.find("</table:table-row>", m.end()) + len("</table:table-row>")
            if start is None or at != rows[1] + 1 or "table-row-group" in content[start:end]:
                return []
            return [(start, start, "<table:table-header-rows>"), (end, end, "</table:table-header-rows>")]
    return []


def _header_columns(content: str, table: Table, last: int) -> list[tuple[int, int, str]]:
    """Lo mismo con las primeras columnas; un tramo de columnas iguales se parte en dos si hace falta."""
    if not table.columns or re.search(r"<table:table-(?:header-columns|column-group|columns)[\s>]", content[table.head_end: table.rows_at]):
        return []
    at = 0
    for tag, count, _, _ in table.columns:
        at += count
        if at < last:
            continue
        opening = (table.columns[0][0].start(), table.columns[0][0].start(), "<table:table-header-columns>")
        if at == last or not tag[0].endswith("/>"):
            return [opening, (tag.end(), tag.end(), "</table:table-header-columns>")] if at == last else []
        inside, outside = (f"<table:table-column{_with_attr(tag[1] or '', 'table:number-columns-repeated', str(n))}/>" for n in (count - at + last, at - last))
        return [opening, (tag.start(), tag.end(), f"{inside}</table:table-header-columns>{outside}")]
    return []


def _area(table: Table) -> tuple[int, int, int] | None:
    """Primera columna, última y primera fila de lo que se imprime, si la hoja lo dice (con varias zonas, la más ancha)."""
    found = re.findall(r"\.\$?([A-Z]{1,3})\$?(\d{1,7}):[^: ]*?\.\$?([A-Z]{1,3})\$?\d{1,7}(?=\s|$)", unescape(_attr(table.attrs, "table:print-ranges") or ""))
    return max(((_column(a), _column(b), int(row)) for a, row, b in found), key=lambda s: s[1] - s[0], default=None)


def fit_pages(content: str, styles: str, settings: str, fit_width: bool) -> tuple[str, str]:
    """`content.xml` y `styles.xml` con cada hoja ajustada al ancho y con sus títulos repetidos."""
    layouts = {_attr(m["attrs"], "style:name"): m for m in _whole("style:page-layout").finditer(styles)}
    masters = {_attr(m["attrs"], "style:name"): m for m in _whole("style:master-page").finditer(styles)}
    sheets = {_attr(m["attrs"], "style:name"): m for m in _whole("style:style").finditer(content) if 'style:family="table"' in m["attrs"]}
    frozen, headed = _frozen(settings), _headed(content)
    changes: list[tuple[int, int, str]] = []
    new_layouts, new_masters = "", ""
    for n, table in enumerate(_tables(content)):
        area, titles = _area(table), _titles(table, frozen.get(table.name) or Titles(), headed.get(table.name) or [])
        if area:
            titles.rows = titles.rows if titles.rows and titles.rows[0] >= area[2] else None
            titles.columns = titles.columns if titles.columns and titles.columns[0] >= area[0] else None
        rows = _header_rows(content, table, titles.rows) if titles.rows else []
        columns = _header_columns(content, table, titles.columns[1]) if titles.columns else []
        changes += columns + rows  # la última columna acaba donde empieza la primera fila
        if not fit_width:
            continue
        style = sheets.get(_attr(table.attrs, "table:style-name"))
        master = masters.get(_attr(style["attrs"], "style:master-page-name") or "Default") if style else None
        layout = layouts.get(_attr(master["attrs"], "style:page-layout-name")) if master else None
        props = re.search(r"<style:page-layout-properties(\s[^<>]*?)?(?=/?>)", layout[0]) if layout else None
        last = area[1] if area else _last_column(content, table)
        if props is None or table.breaks(last):
            continue
        attrs = props[1] or ""
        if (_attr(attrs, "style:scale-to") or "100%") != "100%" or any(_attr(attrs, f"style:scale-to-{x}") for x in ("pages", "X", "Y")):
            continue
        size = sorted(_points(_attr(attrs, f"fo:page-{x}")) or A4_PT[i] for i, x in enumerate(("width", "height")))
        margin = _points(_attr(attrs, "fo:margin"))
        sides = sum(next(v for v in (_points(_attr(attrs, f"fo:margin-{x}")), margin, MARGIN) if v is not None) for x in ("left", "right"))
        orientation = _attr(attrs, "style:print-orientation")
        width = table.span(area[0] if area else 1, last)
        if width <= size[orientation == "landscape"] - sides:
            continue  # ya cabe
        wide, chosen = page_fit(width, table.span(*titles.columns) if columns else 0.0, (size[0], size[1]), sides, orientation)
        across, down = size if chosen == "portrait" else size[::-1]
        for name, value in (("fo:page-width", f"{across:.2f}pt"), ("fo:page-height", f"{down:.2f}pt"), ("style:print-orientation", chosen),
                            ("style:scale-to-X", str(wide))):
            attrs = _with_attr(attrs, name, value)
        fresh = f"ConversorAjuste{n}"
        new_layouts += _renamed(layout[0], "style:name", fresh).replace(props[0], f"<style:page-layout-properties{attrs}", 1)
        new_masters += _renamed(_renamed(_renamed(master[0], "style:name", fresh), "style:display-name", fresh), "style:page-layout-name", fresh)
        changes.append((style.end(), style.end(), _renamed(_renamed(style[0], "style:name", fresh), "style:master-page-name", fresh)))
        opening = content[table.start: table.head_end]
        changes.append((table.start, table.head_end, _renamed(opening, "table:style-name", fresh)))
    parts, at = [], 0
    for start, end, text in sorted(changes, key=lambda c: c[:2]):
        parts += [content[at:start], text]
        at = end
    content = "".join([*parts, content[at:]])
    if new_layouts:
        layout_end = max(m.end() for m in layouts.values())
        master_end = max(m.end() for m in masters.values())
        for at, text in sorted(((layout_end, new_layouts), (master_end, new_masters)), reverse=True):
            styles = styles[:at] + text + styles[at:]
    return content, styles


def _renamed(xml: str, attr: str, value: str) -> str:
    """El elemento con ese atributo cambiado en su etiqueta de apertura."""
    m = re.match(r"(<[\w:.-]+)([^<>]*?)(/?>)", xml)
    return f"{m[1]}{_with_attr(m[2], attr, value)}{m[3]}{xml[m.end():]}"


# --- El documento --------------------------------------------------------------------------------------------------


def prepare_ods(src: Path, dst: Path, locale: str, fit_width: bool, paged: bool = True) -> Path:
    """El ODS retocado en `dst`, o `src` si no hay nada que cambiar o no se entiende."""
    try:
        with zipfile.ZipFile(src) as zf:
            names = set(zf.namelist())
            styles = _text(zf, "styles.xml")
            where = language(styles, locale)
            original = {"styles.xml": styles, "content.xml": _text(zf, "content.xml") if zf.getinfo("content.xml").file_size <= MAX_PART else ""}
            changed = dict(original)
            if paged and 0 < len(changed["content.xml"]) <= MAX_SCAN:
                settings = _text(zf, "settings.xml") if "settings.xml" in names else ""
                changed["content.xml"], changed["styles.xml"] = fit_pages(changed["content.xml"], styles, settings, fit_width)
            if where:
                for name in names:
                    if re.fullmatch(r"Object [^/]{1,20}/(?:content|styles)\.xml", name) and zf.getinfo(name).file_size <= MAX_SCAN:
                        original[name] = changed[name] = _text(zf, name)  # los gráficos
                changed = {name: localize(xml, where) for name, xml in changed.items()}
                changed["styles.xml"] = _general(changed["styles.xml"], where)
            return _rewrite(zf, dst, {name: xml.encode("utf-8") for name, xml in changed.items() if xml != original[name]})
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - una hoja rara se convierte como siempre, sin el retoque
        log.warning("ODS sin preparar para LibreOffice", exc_info=True)
        return src
