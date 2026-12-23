"""Retoques de un libro de Excel antes de dárselo al LibreOffice de Gotenberg.

1. **Formatos del idioma de la página.** Excel guarda «#,##0.00», «mmmm» o la fecha corta sin decir de qué país son y los
   pinta con la configuración del ordenador. El LibreOffice de Gotenberg arranca en inglés de EE. UU. y no tiene un campo
   para cambiarlo: 2.147,45 € salía «2,147.45 €» y el 5 de diciembre, «12/5/2026». Con el prefijo `[$-C0A]` (español de
   España) LibreOffice usa ese país en cada celda. Los gráficos de Excel, Word y PowerPoint llevan los mismos códigos.
2. **Todas las columnas en el ancho de la página.** Un libro sin ajuste de impresión se parte por columnas («Importe» sola en
   otra hoja). Se le pone el «Ajustar todas las columnas en una página» de Excel, en horizontal si así se lee mejor. No se
   toca una hoja con ajuste, escala o saltos de columna propios, y si reducir la dejaría ilegible se reparte en varias.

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

# Papel de `pageSetup` en puntos (vertical). Sin `paperSize`, el de Gotenberg: A4.
PAPER = {1: (612, 792), 5: (612, 1008), 8: (842, 1191), 9: (595, 842), 11: (420, 595)}
CHAR_PT = 5.25  # un carácter de la letra normal (7 píxeles)
DEFAULT_COLUMN = 48.0
PORTRAIT_SCALE = 0.75  # por debajo de esta reducción se prefiere la hoja apaisada…
EXPLICIT_PORTRAIT_SCALE = 0.6  # …y de esta, si el libro dice «vertical» (Excel lo escribe aunque nadie lo haya elegido)
MIN_SCALE = 0.4  # por debajo no se lee: mejor varias páginas de ancho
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


def fit_sheet(data: bytes, area: tuple[int, int] | None = None, anchors: dict[int, float] | None = None) -> bytes:
    """La hoja con «todas las columnas en una página», o tal cual si ya tiene su propio ajuste. `area`: primera y última
    columna del área de impresión. `anchors`: hasta dónde llegan sus dibujos."""
    start = re.search(rb"<(?:\w+:)?sheetData[\s/>]", data)
    if start is None:
        return data
    closing = data.rfind(b"sheetData>")
    middle_end = closing + len(b"sheetData>") if closing > start.start() else data.index(b">", start.start()) + 1
    head, cells, tail = data[: start.start()].decode("utf-8"), data[start.start(): middle_end], data[middle_end:].decode("utf-8")
    views = re.search(r"</(?:\w+:)?customSheetViews>", tail)  # cada vista guardada lleva su propio pageSetup
    offset = views.end() if views else 0
    before, after = tail[:offset], tail[offset:]
    setup = _tag("pageSetup").search(after)
    attrs = setup["attrs"] if setup else ""
    fit = _tag("pageSetUpPr").search(head)
    if (fit and (_attr(fit["attrs"], "fitToPage") or "0") in ("1", "true")) or (_attr(attrs, "scale") or "100") != "100":
        return data
    breaks = _block(after, "colBreaks")
    if breaks and any(_attr(m["attrs"], "man") in ("1", "true") for m in _tag("brk").finditer(after, *breaks)):
        return data

    columns = Columns(head)
    if area:
        width = columns.span(*area)
    else:
        last = _last_column(head, cells)
        width = max(columns.span(1, last) if last else 0.0, _drawing_edge(anchors or {}, columns))
    short, long = PAPER.get(int(_attr(attrs, "paperSize") or 9), PAPER[9])
    margins = _tag("pageMargins").search(after)
    sides = sum(float(_attr(margins["attrs"], side) or 0.7) for side in ("left", "right")) * 72 if margins else 100.8
    orientation = _attr(attrs, "orientation")
    printable = {"portrait": max(72.0, short - sides), "landscape": max(72.0, long - sides)}
    chosen = "landscape" if orientation == "landscape" else "portrait"
    if chosen == "portrait" and width:
        limit = EXPLICIT_PORTRAIT_SCALE if orientation == "portrait" else PORTRAIT_SCALE
        if printable["portrait"] / width < limit:
            chosen = "landscape"
    wide = max(1, math.ceil(width * MIN_SCALE / printable[chosen] - 0.01)) if width else 1

    # El alto queda libre (0): tantas páginas como hagan falta, con los saltos de fila que tenga la hoja.
    for name, value in (("fitToWidth", str(wide)), ("fitToHeight", "0"), ("orientation", chosen)):
        attrs = _with_attr(attrs, name, value)
    if setup:
        after = after[: setup.start()] + f"<{setup['p']}pageSetup{attrs}/>" + after[setup.end() if setup["end"] else after.index(">", setup.end()) + 1:]
    else:
        following = min((m.start() for name in AFTER_PAGE_SETUP if (m := _tag(name).search(after))), default=after.rfind("</"))
        prefix = start.group(0).decode()[1:].split("sheetData")[0]
        after = after[:following] + f"<{prefix}pageSetup{attrs}/>" + after[following:]
    return _fit_to_page(head).encode("utf-8") + cells + (before + after).encode("utf-8")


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


# --- El libro ------------------------------------------------------------------------------------------------------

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


def _sheets(zf: zipfile.ZipFile) -> dict[str, tuple[int, int] | None]:
    """Cada hoja del libro y las columnas de su área de impresión, si tiene una."""
    root = ElementTree.fromstring(zf.read("xl/workbook.xml"))
    relations = _relations(zf, "xl/workbook.xml")

    def named(tag: str):
        return [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == tag]

    parts = []
    for sheet in named("sheet"):
        rid = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), "")
        parts.append(relations.get(rid, ("", "")))
    areas: dict[int, tuple[int, int]] = {}
    for name in named("definedName"):
        if name.get("name") == "_xlnm.Print_Area" and (name.get("localSheetId") or "").isdigit():
            spans = re.findall(r"\$?([A-Z]{1,3})\$?\d*:\$?([A-Z]{1,3})\$?\d*", name.text or "")
            if spans:  # con varias zonas, cada una va en su página: cuenta la más ancha
                areas[int(name.get("localSheetId"))] = max(((_column(a), _column(b)) for a, b in spans), key=lambda s: s[1] - s[0])
    return {part: areas.get(i) for i, (kind, part) in enumerate(parts) if kind == "worksheet"}


def _text(zf: zipfile.ZipFile, name: str) -> str:
    return zf.read(name).decode("utf-8")


def prepare_xlsx(src: Path, dst: Path, locale: str, fit_width: bool) -> Path:
    """El libro retocado en `dst`, o `src` si no hay nada que cambiar o no se entiende."""
    try:
        with zipfile.ZipFile(src) as zf:
            names = set(zf.namelist())
            changed: dict[str, bytes] = {}
            if locale == "es":
                if "xl/styles.xml" in names:
                    changed["xl/styles.xml"] = localize_styles(_text(zf, "xl/styles.xml")).encode("utf-8")
                changed.update(_charts(zf))
            if fit_width:
                drawings: dict[str, dict[int, float]] = {}  # cada dibujo se lee una vez, aunque lo compartan muchas hojas
                for part, area in _sheets(zf).items():
                    if part not in names or zf.getinfo(part).file_size > MAX_PART:
                        continue
                    anchors: dict[int, float] = {}
                    for target in {target for kind, target in _relations(zf, part).values() if kind == "drawing" and target in names}:
                        if target not in drawings:
                            drawings[target] = _anchors(_text(zf, target)) if zf.getinfo(target).file_size <= MAX_SCAN else {}
                        for col, beyond in drawings[target].items():
                            anchors[col] = max(anchors.get(col, 0.0), beyond)
                    changed[part] = fit_sheet(zf.read(part), area, anchors)
            return _rewrite(zf, dst, changed)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - un libro raro se convierte como siempre, sin el retoque
        log.warning("libro sin preparar para LibreOffice", exc_info=True)
        return src


def _charts(zf: zipfile.ZipFile) -> dict[str, bytes]:
    return {name: localize_chart(_text(zf, name)).encode("utf-8") for name in zf.namelist()
            if re.fullmatch(r"(?:xl|word|ppt)/charts/chart[^/]*\.xml", name)}


def prepare_charts(src: Path, dst: Path, locale: str) -> Path:
    """Un DOCX o un PPTX con los números de sus gráficos en el idioma de la página; `src` si no tiene."""
    if locale != "es":
        return src
    try:
        with zipfile.ZipFile(src) as zf:
            return _rewrite(zf, dst, _charts(zf))
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - igual que prepare_xlsx
        log.warning("gráficos sin preparar para LibreOffice", exc_info=True)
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
