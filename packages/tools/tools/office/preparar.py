"""Retoques de un libro de Excel antes de dárselo al LibreOffice de Gotenberg.

1. **Formatos del idioma de la página.** Excel guarda «#,##0.00», «mmmm» o la fecha corta sin decir de qué país son y los
   pinta con la configuración del ordenador. El LibreOffice de Gotenberg arranca en inglés de EE. UU. y no tiene un campo
   para cambiarlo: 2.147,45 € salía «2,147.45 €» y el 5 de diciembre, «12/5/2026». Con el prefijo `[$-C0A]` (español de
   España) LibreOffice usa ese país en cada celda. Los gráficos de Excel, Word y PowerPoint llevan los mismos códigos.
2. **Todas las columnas en el ancho de la página.** Un libro sin ajuste de impresión se parte por columnas («Importe» sola en
   otra hoja). Se le pone el «Ajustar todas las columnas en una página» de Excel, en horizontal si así se lee mejor. No se
   toca una hoja con ajuste, escala o saltos de columna propios, y si reducir la dejaría ilegible se reparte en varias.
3. **Los títulos de columna en todas las páginas.** Si el libro no dice qué filas se repiten, se repiten las que tiene
   inmovilizadas o el encabezado de su tabla; y si la tabla ocupa varias páginas de ancho, también su primera columna.
4. **A4 en la página en español.** Sin papel dicho, la norma es carta, y eso usa LibreOffice; Excel usa el de la impresora.

El XML se cambia como texto, solo en la cabecera y la cola de cada hoja: las celdas pasan tal cual, sin cargarlas en un
árbol, y se conservan los espacios de nombres. El archivo lo manda cualquiera, así que cada búsqueda recorre el texto un
número fijo de veces (nada de `.*?</x>`, que con etiquetas sin cerrar es cuadrático). Es una mejora, nunca un motivo para fallar: lo que no se entiende se queda
como estaba.
"""
from __future__ import annotations

import logging
import math
import posixpath
import re
import zipfile
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from billiard.exceptions import SoftTimeLimitExceeded
from defusedxml import ElementTree

log = logging.getLogger("worker")

# Una hoja mayor (descomprimida) no se retoca: habría que tenerla entera en memoria.
MAX_PART = 150 * 1024 * 1024
# Se busca la última columna con contenido leyendo las celdas; en hojas mayores se toma la que declara la hoja.
MAX_SCAN = 30 * 1024 * 1024

ATTRS = r"""(?:[^<>"']|"[^"]*"|'[^']*')*"""


def _tag(name: str) -> re.Pattern[str]:
    """Etiqueta de apertura (o vacía) con su prefijo, sus atributos y su «/»; un «>» entre comillas no la cierra."""
    return re.compile(rf"<(?P<p>(?:\w+:)?){name}(?P<attrs>(?:\s{ATTRS}?)?)(?P<end>/?)>")


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf"""(?<![\w:]){name}\s*=\s*(?:"([^"]*)"|'([^']*)')""", attrs)
    return None if m is None else m.group(1) if m.group(1) is not None else m.group(2)


def _with_attr(attrs: str, name: str, value: str) -> str:
    clean = re.sub(rf"""\s(?<![\w:]){name}\s*=\s*(?:"[^"]*"|'[^']*')""", "", attrs).rstrip()
    return f'{clean} {name}="{value}"'


def _block(xml: str, name: str) -> tuple[int, int] | None:
    """Dónde empieza y acaba el primer elemento con ese nombre, si está cerrado."""
    opening = _tag(name).search(xml)
    if opening is None or opening["end"]:
        return None
    closing = f"</{opening['p']}{name}>"
    at = xml.find(closing, opening.end())
    return None if at < 0 else (opening.start(), at + len(closing))


# --- Formatos ------------------------------------------------------------------------------------------------------

# Español de España en LibreOffice; `40A` (ordenación tradicional), que escriben muchos Excel, lo pinta en inglés.
SPANISH = "C0A"
SPAIN = {"40A", SPANISH}
_LCID = re.compile(r"\[\$[^\[\]\-]{0,20}-([0-9A-Fa-f]{1,8})\]")
_LOCALE = re.compile(r"\[\$-[0-9A-Za-z,\-]{1,40}\]")
# Formatos numerados que Excel no escribe en el archivo porque los pone él según el país (ECMA-376, 18.8.30).
BUILTIN = {
    0: "General", 1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 11: "0.00E+00", 12: "# ?/?", 13: "# ??/??",
    5: '#,##0\\ "€";\\-#,##0\\ "€"', 6: '#,##0\\ "€";[Red]\\-#,##0\\ "€"', 7: '#,##0.00\\ "€";\\-#,##0.00\\ "€"',
    8: '#,##0.00\\ "€";[Red]\\-#,##0.00\\ "€"',
    14: "dd/mm/yyyy", 15: "d\\-mmm\\-yy", 16: "d\\-mmm", 17: "mmm\\-yy", 18: "h:mm AM/PM", 19: "h:mm:ss AM/PM", 20: "h:mm", 21: "h:mm:ss",
    22: "dd/mm/yyyy h:mm", 37: "#,##0;\\-#,##0", 38: "#,##0;[Red]\\-#,##0", 39: "#,##0.00;\\-#,##0.00", 40: "#,##0.00;[Red]\\-#,##0.00",
    45: "mm:ss", 46: "[h]:mm:ss", 47: "mm:ss.0", 48: "##0.0E+0",
}
LONG_DATE = 'dddd, d "de" mmmm "de" yyyy'


def localized(code: str, lcid: str = SPANISH) -> str:
    """El mismo formato con el país dicho. El que ya lo lleva se queda como está, salvo la fecha y la hora «del sistema»
    (F800 y F400), que son las del país, y el español tradicional."""
    low = code.lower()
    if "[$-f800]" in low:
        return f"[$-{lcid}]{LONG_DATE}"
    if "[$-f400]" in low:
        return f"[$-{lcid}]h:mm:ss"
    if _LOCALE.search(code):
        return re.sub(r"\[\$-0*40A\]", f"[$-{SPANISH}]", code, flags=re.I)
    return code if not code.strip() or code.strip() == "@" else f"[$-{lcid}]{code}"


def _escape(code: str) -> str:
    return code.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _unescape(code: str) -> str:
    return code.replace("&quot;", '"').replace("&apos;", "'").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _with_code(m: re.Match[str], lcid: str) -> str:
    code = _attr(m["attrs"], "formatCode")
    if code is None:
        return m.group(0)
    return f"<{m['p']}numFmt{_with_attr(m['attrs'], 'formatCode', _escape(localized(_unescape(code), lcid)))}{m['end']}>"


def _region(codes: str) -> str:
    """El país hispano que ya dicen las monedas o las fechas del libro («[$$-80A]», México, con punto decimal); si no dice
    ninguno, o también dice España, España."""
    found = {m.group(1)[-4:].upper().lstrip("0") for m in _LCID.finditer(codes)}
    spanish = {code for code in found if code.endswith("0A")}
    return min(spanish) if len(spanish) == 1 and not spanish & SPAIN else SPANISH


def localize_styles(xml: str) -> str:
    """`xl/styles.xml` con el país en cada formato, también en los numerados que usan las celdas."""
    lcid = _region(_unescape(xml))
    block = _block(xml, "numFmts") or (0, 0)
    declared = {int(v) for m in _tag("numFmt").finditer(xml, *block) if (v := _attr(m["attrs"], "numFmtId") or "").isdigit()}
    xml = _tag("numFmt").sub(lambda m: _with_code(m, lcid), xml)
    new: dict[int, int] = {}
    free = max([200, *declared]) + 1

    def xf(m: re.Match[str]) -> str:
        nonlocal free
        value = _attr(m["attrs"], "numFmtId") or "0"
        number = int(value) if value.isdigit() else -1
        if number in declared or number not in BUILTIN:
            return m.group(0)
        if number not in new:
            new[number], free = free, free + 1
        return f"<{m['p']}xf{_with_attr(m['attrs'], 'numFmtId', str(new[number]))}{m['end']}>"

    for name in ("cellStyleXfs", "cellXfs"):
        if found := _block(xml, name):
            xml = xml[: found[0]] + _tag("xf").sub(xf, xml[found[0]: found[1]]) + xml[found[1]:]
    if not new:
        return xml
    root = _tag("styleSheet").search(xml)
    if root is None:
        return xml
    p = root["p"]
    entries = "".join(f'<{p}numFmt numFmtId="{k}" formatCode="{_escape(localized(BUILTIN[n], lcid))}"/>' for n, k in new.items())
    existing = _tag("numFmts").search(xml)
    if existing is None:
        return xml[: root.end()] + f'<{p}numFmts count="{len(new)}">{entries}</{p}numFmts>' + xml[root.end():]
    head = f"<{p}numFmts{_with_attr(existing['attrs'], 'count', str(len(declared) + len(new)))}>"
    tail = xml[existing.end():]
    return xml[: existing.start()] + head + entries + (f"</{p}numFmts>" + tail if existing["end"] else tail)


def localize_chart(xml: str) -> str:
    """Los ejes y las etiquetas de un gráfico (`c:numFmt` y `c:formatCode`)."""
    xml = _tag("numFmt").sub(lambda m: _with_code(m, SPANISH), xml)
    return re.sub(r"(<((?:\w+:)?)formatCode>)([^<]*)(</\2formatCode>)",
                  lambda m: m.group(1) + _escape(localized(_unescape(m.group(3)))) + m.group(4), xml)


# --- Ajuste al ancho -----------------------------------------------------------------------------------------------

# Papel de `pageSetup` en puntos (vertical).
PAPER = {1: (612, 792), 5: (612, 1008), 8: (842, 1191), 9: (595, 842), 11: (420, 595)}
CHAR_PT = 5.25  # un carácter de la letra normal (7 píxeles)
DEFAULT_COLUMN = 48.0
PORTRAIT_SCALE = 0.75  # por debajo de esta reducción se prefiere la hoja apaisada…
EXPLICIT_PORTRAIT_SCALE = 0.6  # …y de esta, si el libro dice «vertical» (Excel lo escribe aunque nadie lo haya elegido)
MIN_SCALE = 0.55  # por debajo no se lee (la letra de 11 puntos se queda en 6): mejor varias páginas de ancho
LETTER, A4 = 1, 9  # sin papel dicho, carta (ECMA-376, 18.3.1.63)
MAX_TITLE_ROWS = 4  # con más filas inmovilizadas solo se repite la última, que es la de los títulos
MAX_TITLE_WIDTH = 220.0  # columnas repetidas más anchas que esto se comerían la página
EMU_PER_PT = 12700
AFTER_PAGE_SETUP = ("headerFooter", "rowBreaks", "colBreaks", "customProperties", "cellWatches", "ignoredErrors", "smartTags", "drawing",
                    "legacyDrawing", "legacyDrawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts", "extLst")


def _column(letters: str) -> int:
    n = 0
    for c in letters:
        n = n * 26 + ord(c) - 64
    return n


class Columns:
    """Anchos de las columnas de una hoja, en puntos."""

    def __init__(self, head: str):
        fmt = _tag("sheetFormatPr").search(head)
        width = _attr(fmt["attrs"], "defaultColWidth") if fmt else None
        self.default = float(width) * CHAR_PT if width else DEFAULT_COLUMN
        ranges = []
        for m in _tag("col").finditer(head):
            hidden = (_attr(m["attrs"], "hidden") or "0") in ("1", "true")
            value = _attr(m["attrs"], "width")
            points = 0.0 if hidden else float(value) * CHAR_PT if value else self.default
            ranges.append((int(_attr(m["attrs"], "min") or 1), int(_attr(m["attrs"], "max") or 1), points))
        # Por orden y sin solaparse, con el ancho de lo que hay antes de cada tramo: `span` no los recorre todos.
        self.ranges: list[tuple[int, int, float, float]] = []
        done, before = 0, 0.0
        for first, last, points in sorted(ranges):
            first = max(first, done + 1)
            if last < first:
                continue
            before += (first - done - 1) * self.default
            self.ranges.append((first, last, points, before))
            done, before = last, before + (last - first + 1) * points

    def _until(self, column: int) -> float:
        """Ancho de las columnas de la primera a `column`."""
        i = bisect_right(self.ranges, column, key=lambda r: r[0]) - 1
        if i < 0:
            return max(0, column) * self.default
        first, last, points, before = self.ranges[i]
        return before + (min(column, last) - first + 1) * points + max(0, column - last) * self.default

    def span(self, first: int, last: int) -> float:
        """Ancho de `first` a `last`, las dos incluidas (desde 1)."""
        return self._until(last) - self._until(first - 1)


# El grupo atómico y el cuantificador posesivo evitan que una celda con mil «r=» se lea mil veces.
CELL = re.compile(rb"""<(?:\w+:)?c\s(?>[^<>]*?(?<![\w:])r="([A-Z]{1,3})\d+")[^<>]*+(?<!/)>""")


def _last_column(head: str, data: bytes) -> int:
    if len(data) <= MAX_SCAN:
        used = {m.group(1) for m in CELL.finditer(data)}
        if used:
            return max(_column(c.decode()) for c in used)
    m = _tag("dimension").search(head)
    ref = re.fullmatch(r"(?:[A-Z]+\d+:)?([A-Z]{1,3})\d+", (_attr(m["attrs"], "ref") or "") if m else "")
    return _column(ref.group(1)) if ref else 0


ONE_CELL = re.compile(r"<(?:\w+:)?oneCellAnchor[\s>]")


def _anchors(xml: str) -> dict[int, float]:
    """Hasta dónde llega un dibujo: a cada columna, lo que sobresale de ella, en puntos, el gráfico que más lo hace."""
    found: dict[int, float] = {}
    for m in re.finditer(r"<(?:\w+:)?to>\s*<(?:\w+:)?col>(\d{1,7})<", xml):
        found.setdefault(int(m[1]) + 1, 0.0)
    starts = [m.start() for m in ONE_CELL.finditer(xml)]
    for start, end in zip(starts, [*starts[1:], len(xml)], strict=False):
        col = re.compile(r"<(?:\w+:)?col>(\d{1,7})<").search(xml, start, end)
        size = re.compile(r"<(?:\w+:)?ext\s[^<>]*?cx=\"(\d{1,12})\"").search(xml, col.end(), end) if col else None
        if size:
            found[int(col[1])] = max(found.get(int(col[1]), 0.0), int(size[1]) / EMU_PER_PT)
    return found


def _drawing_edge(anchors: dict[int, float], columns: Columns) -> float:
    """Borde derecho, en puntos, del dibujo o gráfico que más sobresale."""
    return max((columns.span(1, col) + beyond for col, beyond in anchors.items()), default=0.0)


def _split(data: bytes) -> tuple[str, bytes, str] | None:
    """Lo de antes de las celdas, las celdas y lo de después."""
    start = re.search(rb"<(?:\w+:)?sheetData[\s/>]", data)
    if start is None:
        return None
    closing = data.rfind(b"sheetData>")
    end = closing + len(b"sheetData>") if closing > start.start() else data.index(b">", start.start()) + 1
    return data[: start.start()].decode("utf-8"), data[start.start(): end], data[end:].decode("utf-8")


def _own_layout(head: str, after: str, attrs: str) -> bool:
    """¿Trae la hoja su propio ajuste, escala o saltos de columna?"""
    fit = _tag("pageSetUpPr").search(head)
    if (fit and (_attr(fit["attrs"], "fitToPage") or "0") in ("1", "true")) or (_attr(attrs, "scale") or "100") != "100":
        return True
    breaks = _block(after, "colBreaks")
    return bool(breaks) and any(_attr(m["attrs"], "man") in ("1", "true") for m in _tag("brk").finditer(after, *breaks))


def fit_sheet(data: bytes, area: tuple[int, int] | None = None, anchors: dict[int, float] | None = None,
              repeated: tuple[int, int] | None = None, paper: int | None = None, fit: bool = True) -> bytes:
    """La hoja con «todas las columnas en una página», salvo que ya tenga su propio ajuste o no se quiera (`fit`), y con
    papel. `area`: primera y última columna del área de impresión. `anchors`: hasta dónde llegan sus dibujos. `repeated`:
    columnas que se repiten en cada página. `paper`: el de una hoja que no lo dice."""
    parts = _split(data)
    if parts is None:
        return data
    head, cells, tail = parts
    views = re.search(r"</(?:\w+:)?customSheetViews>", tail)  # cada vista guardada lleva su propio pageSetup
    offset = views.end() if views else 0
    before, after = tail[:offset], tail[offset:]
    setup = _tag("pageSetup").search(after)
    attrs = setup["attrs"] if setup else ""
    changes = {} if (_attr(attrs, "paperSize") or "0") != "0" or paper is None else {"paperSize": str(paper)}
    if fit and not _own_layout(head, after, attrs):
        changes |= _fitted(head, cells, after, attrs, area, anchors or {}, repeated, paper or LETTER)
        head = _fit_to_page(head)
    if not changes:
        return data
    for name, value in changes.items():
        attrs = _with_attr(attrs, name, value)
    if setup:
        after = after[: setup.start()] + f"<{setup['p']}pageSetup{attrs}/>" + after[setup.end() if setup["end"] else after.index(">", setup.end()) + 1:]
    else:
        following = min((m.start() for name in AFTER_PAGE_SETUP if (m := _tag(name).search(after))), default=after.rfind("</"))
        prefix = re.match(rb"<((?:\w+:)?)", cells).group(1).decode()
        after = after[:following] + f"<{prefix}pageSetup{attrs}/>" + after[following:]
    return head.encode("utf-8") + cells + (before + after).encode("utf-8")


def _fitted(head: str, cells: bytes, after: str, attrs: str, area: tuple[int, int] | None, anchors: dict[int, float],
            repeated: tuple[int, int] | None, paper: int) -> dict[str, str]:
    """Los atributos de `pageSetup` con los que caben todas las columnas."""
    columns = Columns(head)
    if area:
        width = columns.span(*area)
    else:
        last = _last_column(head, cells)
        width = max(columns.span(1, last) if last else 0.0, _drawing_edge(anchors, columns))
    short, long = PAPER.get(int(_attr(attrs, "paperSize") or 0) or paper, PAPER[A4])
    margins = _tag("pageMargins").search(after)
    sides = sum(float(_attr(margins["attrs"], side) or 0.7) for side in ("left", "right")) * 72 if margins else 100.8
    again = columns.span(*repeated) if repeated else 0.0
    wide, chosen = page_fit(width, again, (short, long), sides, _attr(attrs, "orientation"))
    # El alto queda libre (0): tantas páginas como hagan falta, con los saltos de fila que tenga la hoja.
    return {"fitToWidth": str(wide), "fitToHeight": "0", "orientation": chosen}


def page_fit(width: float, again: float, paper: tuple[float, float], sides: float, orientation: str | None) -> tuple[int, str]:
    """Páginas de ancho y orientación para `width` puntos de columnas, de las que `again` se repiten en cada página. `paper`:
    lado corto y largo. `sides`: los dos márgenes. `orientation`: la que dice el documento, si dice alguna."""
    printable = {"portrait": max(72.0, paper[0] - sides), "landscape": max(72.0, paper[1] - sides)}
    chosen = "landscape" if orientation == "landscape" else "portrait"
    if chosen == "portrait" and width:
        limit = EXPLICIT_PORTRAIT_SCALE if orientation == "portrait" else PORTRAIT_SCALE
        if printable["portrait"] / width < limit:
            chosen = "landscape"
    # A partir de la segunda, cada página de ancho lleva también las columnas repetidas y le caben menos nuevas.
    page = printable[chosen] / MIN_SCALE
    wide = max(1, 1 + math.ceil((width - page) / max(page - again, page / 2) - 0.01)) if width else 1
    return wide, chosen


def _fit_to_page(head: str) -> str:
    """`<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>`, sin perder lo que ya diga `sheetPr` (el color de la pestaña)."""
    fit = _tag("pageSetUpPr").search(head)
    if fit:
        return head[: fit.start()] + f"<{fit['p']}pageSetUpPr{_with_attr(fit['attrs'], 'fitToPage', '1')}{fit['end']}>" + head[fit.end():]
    sheet = _tag("sheetPr").search(head)
    if sheet is None:
        root = _tag("worksheet").search(head)
        if root is None:
            return head
        return head[: root.end()] + f'<{root["p"]}sheetPr><{root["p"]}pageSetUpPr fitToPage="1"/></{root["p"]}sheetPr>' + head[root.end():]
    new = f'<{sheet["p"]}pageSetUpPr fitToPage="1"/>'
    closing = f"</{sheet['p']}sheetPr>"
    if sheet["end"]:
        return head[: sheet.start()] + f"<{sheet['p']}sheetPr{sheet['attrs']}>{new}{closing}" + head[sheet.end():]
    return head.replace(closing, new + closing, 1)


# --- Títulos que se repiten ----------------------------------------------------------------------------------------


@dataclass
class Titles:
    """Filas y columnas que se repiten en cada página, desde 1 y con las dos incluidas."""
    rows: tuple[int, int] | None = None
    columns: tuple[int, int] | None = None


def _cell(ref: str | None) -> tuple[int, int] | None:
    """(columna, fila) de «C5»."""
    m = re.fullmatch(r"\$?([A-Z]{1,3})\$?(\d{1,7})", ref or "")
    return (_column(m[1]), int(m[2])) if m else None


def _frozen(head: str) -> Titles:
    """Lo que la hoja tiene inmovilizado: es lo que su autor quiere ver siempre."""
    view, pane = _tag("sheetView").search(head), _tag("pane").search(head)
    if view is None or pane is None or not (_attr(pane["attrs"], "state") or "").startswith("frozen"):
        return Titles()
    column, row = _cell(_attr(view["attrs"], "topLeftCell")) or (1, 1)  # se puede inmovilizar con la hoja desplazada
    across, down = (int(float(_attr(pane["attrs"], name) or 0)) for name in ("xSplit", "ySplit"))
    first = row if down <= MAX_TITLE_ROWS else row + down - 1
    return Titles((first, row + down - 1) if 0 < down < 1000 else None, (column, column + across - 1) if 0 < across < 100 else None)


def _last_row(cells: bytes) -> int:
    at = max(cells.rfind(b"<row "), cells.rfind(b":row "))
    m = re.search(rb"\sr=\"(\d{1,7})\"", cells[at: at + 400]) if at >= 0 else None
    return int(m[1]) if m else 0


def sheet_titles(data: bytes, table: str | None, area: tuple[int, int, int] | None = None) -> Titles:
    """Qué repetir en cada página de una hoja. `table`: el rango de su única tabla con encabezado. `area`: primera columna,
    última columna y primera fila del área de impresión."""
    parts = _split(data)
    if parts is None:
        return Titles()
    head, cells, tail = parts
    found = _frozen(head)
    if table is None and (m := _tag("autoFilter").search(tail)):
        table = _attr(m["attrs"], "ref")
    corners = [_cell(ref) for ref in (table or "").split(":")]
    # Con más cosas debajo de la tabla, su encabezado no es el de lo que sale en las páginas siguientes.
    if len(corners) == 2 and all(corners) and (corners[1][1] == corners[0][1] or corners[1][1] >= _last_row(cells) * 0.8):
        (left, top), _ = corners
        found.rows = found.rows or (top, top)
        found.columns = found.columns or (left, left)
    if found.columns and Columns(head).span(*found.columns) > MAX_TITLE_WIDTH:
        found.columns = None
    if area:  # lo que se ha dejado fuera de lo que se imprime no vuelve
        found.rows = found.rows if found.rows and found.rows[0] >= area[2] else None
        found.columns = found.columns if found.columns and found.columns[0] >= area[0] else None
    return found


def _letters(column: int) -> str:
    out = ""
    while column:
        column, rest = divmod(column - 1, 26)
        out = chr(65 + rest) + out
    return out


def _with_titles(xml: str, titles: dict[int, tuple[str, Titles]]) -> str:
    """`xl/workbook.xml` con las filas y columnas que se repiten en cada hoja (posición → nombre y títulos)."""
    names = {}
    for i, (sheet, found) in titles.items():
        quoted = "'" + sheet.replace("'", "''") + "'!"
        ranges = [f"${_letters(found.columns[0])}:${_letters(found.columns[1])}"] if found.columns else []
        ranges += [f"${found.rows[0]}:${found.rows[1]}"] if found.rows else []
        if ranges:
            names[i] = _escape(",".join(quoted + r for r in ranges))
    last = [m for name in ("sheets", "functionGroups", "externalReferences") if (m := _block(xml, name))]
    if not names or not last:
        return xml
    p = _tag("sheets").search(xml)["p"]
    entries = "".join(f'<{p}definedName name="{PRINT_TITLES}" localSheetId="{i}">{text}</{p}definedName>' for i, text in names.items())
    if existing := _block(xml, "definedNames"):
        at = existing[1] - len(f"</{p}definedNames>")
        return xml[:at] + entries + xml[at:]
    xml = _tag("definedNames").sub("", xml, count=1)  # `<definedNames/>`: así lo deja openpyxl si no hay ninguno
    at = max(end for _, end in last)
    return xml[:at] + f"<{p}definedNames>{entries}</{p}definedNames>" + xml[at:]


# --- El libro ------------------------------------------------------------------------------------------------------

PRINT_TITLES = "_xlnm.Print_Titles"

REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"


def _relations(zf: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """`Id` → (tipo, parte) de las relaciones internas de una parte."""
    folder, name = posixpath.split(part)
    try:
        root = ElementTree.fromstring(zf.read(f"{folder}/_rels/{name}.rels"))
    except KeyError:
        return {}
    return {r.get("Id", ""): (r.get("Type", "").rsplit("/", 1)[-1], posixpath.normpath(posixpath.join(folder, r.get("Target", ""))).lstrip("/"))
            for r in root.iter(REL) if r.get("TargetMode") != "External"}


@dataclass
class Sheet:
    index: int
    name: str
    area: tuple[int, int, int] | None  # primera columna, última columna y primera fila de lo que se imprime
    titles: Titles | None  # las filas y columnas que el libro ya dice que se repiten


def _sheets(zf: zipfile.ZipFile) -> dict[str, Sheet]:
    """Cada hoja de cálculo del libro, por su parte."""
    root = ElementTree.fromstring(zf.read("xl/workbook.xml"))
    relations = _relations(zf, "xl/workbook.xml")

    def named(tag: str):
        return [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == tag]

    parts = []
    for sheet in named("sheet"):
        rid = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), "")
        parts.append((sheet.get("name") or "", *relations.get(rid, ("", ""))))
    areas: dict[int, tuple[int, int, int]] = {}
    titles: dict[int, Titles] = {}
    for name in named("definedName"):
        if not (name.get("localSheetId") or "").isdigit():
            continue
        sheet = int(name.get("localSheetId"))
        if name.get("name") == PRINT_TITLES:
            columns = re.search(r"\$([A-Z]{1,3}):\$([A-Z]{1,3})(?![\w$])", name.text or "")
            titles[sheet] = Titles(columns=(_column(columns[1]), _column(columns[2])) if columns else None)
        elif name.get("name") == "_xlnm.Print_Area":
            spans = re.findall(r"\$?([A-Z]{1,3})\$?(\d{0,7}):\$?([A-Z]{1,3})\$?\d*", name.text or "")
            if spans:  # con varias zonas, cada una va en su página: cuenta la más ancha
                areas[sheet] = max(((_column(a), _column(b), int(row or 1)) for a, row, b in spans), key=lambda s: s[1] - s[0])
    return {part: Sheet(i, name, areas.get(i), titles.get(i)) for i, (name, kind, part) in enumerate(parts) if kind == "worksheet"}


def _table(zf: zipfile.ZipFile, relations: dict[str, tuple[str, str]], names: set[str]) -> str | None:
    """El rango de la tabla de una hoja, si solo tiene una y lleva encabezado."""
    parts = [target for kind, target in relations.values() if kind == "table"]
    if len(parts) != 1 or parts[0] not in names or zf.getinfo(parts[0]).file_size > MAX_SCAN:
        return None
    m = _tag("table").search(_text(zf, parts[0]))
    return _attr(m["attrs"], "ref") if m and _attr(m["attrs"], "headerRowCount") != "0" else None


def _text(zf: zipfile.ZipFile, name: str) -> str:
    return zf.read(name).decode("utf-8")


def prepare_xlsx(src: Path, dst: Path, locale: str, fit_width: bool, paged: bool = True) -> Path:
    """El libro retocado en `dst`, o `src` si no hay nada que cambiar o no se entiende. Sin `paged`, cada hoja va en una sola
    página del tamaño que haga falta: ni papel ni títulos repetidos."""
    try:
        with zipfile.ZipFile(src) as zf:
            names = set(zf.namelist())
            changed: dict[str, bytes] = {}
            if locale == "es":
                if "xl/styles.xml" in names:
                    changed["xl/styles.xml"] = localize_styles(_text(zf, "xl/styles.xml")).encode("utf-8")
                changed.update(_charts(zf))
            if paged:
                titles: dict[int, tuple[str, Titles]] = {}
                drawings: dict[str, dict[int, float]] = {}  # cada dibujo se lee una vez, aunque lo compartan muchas hojas
                for part, sheet in _sheets(zf).items():
                    if part not in names or zf.getinfo(part).file_size > MAX_PART:
                        continue
                    data, relations = zf.read(part), _relations(zf, part)
                    found = sheet.titles
                    if found is None:
                        found = sheet_titles(data, _table(zf, relations, names), sheet.area)
                        titles[sheet.index] = (sheet.name, found)
                    anchors: dict[int, float] = {}
                    for target in {target for kind, target in relations.values() if kind == "drawing" and target in names}:
                        if target not in drawings:
                            drawings[target] = _anchors(_text(zf, target)) if zf.getinfo(target).file_size <= MAX_SCAN else {}
                        for col, beyond in drawings[target].items():
                            anchors[col] = max(anchors.get(col, 0.0), beyond)
                    fitted = fit_sheet(data, sheet.area and sheet.area[:2], anchors, found.columns, A4 if locale == "es" else None, fit_width)
                    if fitted != data:
                        changed[part] = fitted
                workbook = _text(zf, "xl/workbook.xml")
                if (with_titles := _with_titles(workbook, titles)) != workbook:
                    changed["xl/workbook.xml"] = with_titles.encode("utf-8")
            return _rewrite(zf, dst, changed)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - un libro raro se convierte como siempre, sin el retoque
        log.warning("libro sin preparar para LibreOffice", exc_info=True)
        return src


def _charts(zf: zipfile.ZipFile) -> dict[str, bytes]:
    return {name: localize_chart(_text(zf, name)).encode("utf-8") for name in zf.namelist()
            if re.fullmatch(r"(?:xl|word|ppt)/charts/chart[^/]*\.xml", name)}


# --- Word, PowerPoint y RTF ----------------------------------------------------------------------------------------

DOCUMENT = "word/document.xml"


def _with_page_size(xml: str) -> str:
    """Un Word que no dice el tamaño de la página, en A4: por norma sería carta (ECMA-376, 17.6.13)."""
    if _tag("pgSz").search(xml):
        return xml
    root = _tag("document").search(xml)
    if root is None:
        return xml
    p = root["p"]
    size = f'<{p}pgSz {p}w="11906" {p}h="16838"/>'
    xml = _tag("sectPr").sub(lambda m: f"<{p}sectPr{m['attrs']}>{size}" + (f"</{p}sectPr>" if m["end"] else ""), xml)
    end = xml.rfind(f"</{p}body>")
    if end < 0 or xml.rfind(f"<{p}sectPr", 0, end) >= 0:
        return xml
    return f"{xml[:end]}<{p}sectPr>{size}</{p}sectPr>{xml[end:]}"


TABLE_STYLES = "ppt/tableStyles.xml"
# «Estilo medio 2», el que PowerPoint pone a una tabla nueva, sin énfasis y con cada uno de los seis.
MEDIUM_2 = {"{073A0DAA-6AF3-43AB-8588-CEC1D06C72B9}": ("Medium Style 2", "dk1"),
            **{guid: (f"Medium Style 2 - Accent {n}", f"accent{n}") for n, guid in enumerate((
                "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}", "{21E4AEA4-8DFA-4A89-87EB-49C32662AFE0}", "{F5AB1C69-6EDB-4FF4-983F-18BD219EF322}",
                "{00A15C55-8517-42AA-B614-E9B94910E393}", "{7DF18680-E054-41AD-8BC1-D1AEF772440D}", "{93296810-A885-4BE3-A3E7-6D5BEEA58F35}"), 1)}}


def _medium_2(guid: str) -> str:
    """La definición del estilo, la misma que escribe PowerPoint."""
    name, color = MEDIUM_2[guid]

    def edges(width: int, *sides: str) -> str:
        line = f'<a:ln w="{width}" cmpd="sng"><a:solidFill><a:schemeClr val="lt1"/></a:solidFill></a:ln>'
        return "<a:tcBdr>" + "".join(f"<a:{side}>{line}</a:{side}>" for side in sides) + "</a:tcBdr>"

    def part(tag: str, borders: str, tint: int | None, strong: bool = False, text: str = "") -> str:
        shade = f'<a:schemeClr val="{color}">' + (f'<a:tint val="{tint}"/>' if tint else "") + "</a:schemeClr>"
        bold = ' b="on"' if strong else ""
        font = f'<a:tcTxStyle{bold}><a:fontRef idx="minor"><a:prstClr val="black"/></a:fontRef><a:schemeClr val="{text}"/></a:tcTxStyle>' if text else ""
        return f"<a:{tag}>{font}<a:tcStyle>{borders}<a:fill><a:solidFill>{shade}</a:solidFill></a:fill></a:tcStyle></a:{tag}>"

    return (f'<a:tblStyle styleId="{guid}" styleName="{name}">'
            + part("wholeTbl", edges(12700, "left", "right", "top", "bottom", "insideH", "insideV"), 20000, text="dk1")
            + part("band1H", "<a:tcBdr/>", 40000) + part("band1V", "<a:tcBdr/>", 40000)
            + part("lastCol", "<a:tcBdr/>", None, True, "lt1") + part("firstCol", "<a:tcBdr/>", None, True, "lt1")
            + part("lastRow", edges(38100, "top"), None, True, "lt1") + part("firstRow", edges(38100, "bottom"), None, True, "lt1")
            + "</a:tblStyle>")


def _table_styles(zf: zipfile.ZipFile) -> dict[str, bytes]:
    """PowerPoint sabe de memoria cómo es su estilo de tabla, y muchos programas ponen solo su identificador. LibreOffice acierta
    con los colores, pero deja la cabecera y el total sin negrita: aquí se añade la definición que falta."""
    names = zf.namelist()
    if TABLE_STYLES not in names:
        return {}
    xml = _text(zf, TABLE_STYLES)
    missing = [guid for guid in MEDIUM_2 if f'styleId="{guid}"' not in xml]
    used, left = set(), MAX_SCAN
    for name in names:
        size = zf.getinfo(name).file_size
        if re.fullmatch(r"ppt/slides/slide\d+\.xml", name) and size <= left:
            left -= size
            slide = zf.read(name)
            used.update(guid for guid in missing if guid.encode() in slide)
    root = _tag("tblStyleLst").search(xml)
    if not used or root is None or root["p"] != "a:":
        return {}
    added = "".join(_medium_2(guid) for guid in missing if guid in used)
    opening = f"<a:tblStyleLst{root['attrs']}>"
    return {TABLE_STYLES: (xml[: root.start()] + opening + added + ("</a:tblStyleLst>" if root["end"] else "") + xml[root.end():]).encode("utf-8")}


def prepare_rtf(src: Path, dst: Path, locale: str) -> Path:
    """WordPad y muchos programas guardan el RTF sin decir el papel, y sin él la norma es carta: en la página en español, A4."""
    data = src.read_bytes() if locale == "es" and src.stat().st_size <= MAX_PART else b""
    start = re.match(rb"\s*\{\\rtf\d*", data)
    if start is None or b"\\paperw" in data or b"\\landscape" in data:
        return src
    dst.write_bytes(data[: start.end()] + b"\\paperw11906\\paperh16838" + data[start.end():])
    return dst


def prepare_charts(src: Path, dst: Path, locale: str) -> Path:
    """Un DOCX o un PPTX con los números de sus gráficos en el idioma de la página, su papel y sus estilos de tabla; `src` si no hay
    nada que cambiar."""
    try:
        with zipfile.ZipFile(src) as zf:
            changed = _table_styles(zf)
            if locale == "es":
                changed |= _charts(zf)
            if locale == "es" and DOCUMENT in zf.namelist() and zf.getinfo(DOCUMENT).file_size <= MAX_SCAN:
                document = _text(zf, DOCUMENT)
                if (sized := _with_page_size(document)) != document:
                    changed[DOCUMENT] = sized.encode("utf-8")
            return _rewrite(zf, dst, changed)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - igual que prepare_xlsx
        log.warning("documento sin preparar para LibreOffice", exc_info=True)
        return src


def _rewrite(zf: zipfile.ZipFile, dst: Path, changed: dict[str, bytes]) -> Path:
    if not changed:
        return Path(zf.filename)
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED) as out:
        for info in zf.infolist():
            if info.filename in changed:
                out.writestr(info.filename, changed[info.filename])
            else:
                with zf.open(info) as source, out.open(info.filename, "w", force_zip64=info.file_size > 1 << 30) as target:
                    while chunk := source.read(1 << 20):
                        target.write(chunk)
    return dst
