"""La vista de cada hoja al pasar de Excel a ODS y al revés (D-475): filas y columnas inmovilizadas, zoom, cuadrícula y la
hoja que estaba abierta.

LibreOffice guarda todo eso desde la ventana del documento, y al convertir sin interfaz no hay ventana: la cabecera fija de una
tabla larga se perdía. Se lee del original y se escribe en el resultado, sin tocar las celdas. Como en preparar.py, es una
mejora y nunca un motivo para fallar: lo que no se entiende se queda como lo dejó LibreOffice.
"""
from __future__ import annotations

import logging
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import quoteattr

from billiard.exceptions import SoftTimeLimitExceeded
from defusedxml import ElementTree

from tools.office.preparar import MAX_SCAN, _attr, _cell, _letters, _sheets, _tag, _text, _with_attr

log = logging.getLogger("worker")

HEAD = 1 << 16  # la vista va al principio de la hoja, antes de las columnas y las celdas
FROZEN = 2  # el modo «inmovilizado» de HorizontalSplitMode y VerticalSplitMode
CONFIG = "{urn:oasis:names:tc:opendocument:xmlns:config:1.0}"


@dataclass(frozen=True)
class View:
    """`columns` y `rows` son las inmovilizadas; `left` y `top`, las que quedan escondidas antes de ellas."""
    columns: int = 0
    rows: int = 0
    left: int = 0
    top: int = 0
    zoom: int = 100
    grid: bool = True


@dataclass(frozen=True)
class Views:
    sheets: dict[str, View]
    active: str | None = None


def _zoom(value: str | None) -> int:
    n = int(float(value)) if re.fullmatch(r"\d{1,4}(\.\d+)?", value or "") else 100
    return n if 10 <= n <= 400 else 100


def _xlsx_view(head: str) -> View:
    view = _tag("sheetView").search(head)
    if view is None:
        return View()
    attrs = view["attrs"]
    # En «Vista previa de salto de página», `zoomScale` es el de esa vista.
    normal = _attr(attrs, "view") in (None, "normal")
    look = {"zoom": _zoom(_attr(attrs, "zoomScale" if normal else "zoomScaleNormal")), "grid": _attr(attrs, "showGridLines") not in ("0", "false")}
    pane = None if view["end"] else _tag("pane").search(head, view.end())
    if pane is None or not (_attr(pane["attrs"], "state") or "").startswith("frozen"):
        return View(**look)
    columns, rows = (int(float(_attr(pane["attrs"], name) or 0)) for name in ("xSplit", "ySplit"))
    column, row = _cell(_attr(attrs, "topLeftCell")) or (1, 1)
    return View(columns, rows, column - 1 if columns else 0, row - 1 if rows else 0, **look)


def read_xlsx(path: Path) -> Views:
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        sheets = _sheets(zf)
        views = {}
        for part, sheet in sheets.items():
            if part in names:
                with zf.open(part) as data:
                    views[sheet.name] = _xlsx_view(data.read(HEAD).decode("utf-8", "ignore"))
        book = _tag("workbookView").search(_text(zf, "xl/workbook.xml"))
        tab = _attr(book["attrs"], "activeTab") if book else None
        open_tab = int(tab) if (tab or "").isdigit() else 0
        return Views(views, next((s.name for s in sheets.values() if s.index == open_tab), None))


def read_ods(path: Path) -> Views:
    with zipfile.ZipFile(path) as zf:
        if "settings.xml" not in zf.namelist() or zf.getinfo("settings.xml").file_size > MAX_SCAN:
            return Views({})
        root = ElementTree.fromstring(zf.read("settings.xml"))

    def items(element) -> dict[str, str]:
        return {e.get(f"{CONFIG}name", ""): e.text or "" for e in element if e.tag == f"{CONFIG}config-item"}

    def number(values: dict[str, str], name: str) -> int:
        return int(values[name]) if re.fullmatch(r"\d{1,7}", values.get(name, "")) else 0

    tables = next((e for e in root.iter(f"{CONFIG}config-item-map-named") if e.get(f"{CONFIG}name") == "Tables"), None)
    if tables is None:
        return Views({})
    whole = next((items(e) for e in root.iter(f"{CONFIG}config-item-map-entry") if tables in list(e)), {})
    sheets = {}
    for entry in tables:
        own = items(entry)
        # Inmovilizar con la hoja desplazada deja filas escondidas antes: la posición cuenta desde el principio de la hoja.
        spans = []
        for axis, first in (("Horizontal", "PositionLeft"), ("Vertical", "PositionTop")):
            end = number(own, f"{axis}SplitPosition") if number(own, f"{axis}SplitMode") == FROZEN else 0
            start = min(number(own, first), end)
            spans.append((end - start, start if end > start else 0))
        (columns, left), (rows, top) = spans
        sheets[entry.get(f"{CONFIG}name", "")] = View(columns, rows, left, top, _zoom(own.get("ZoomValue") or whole.get("ZoomValue")),
                                                      (own.get("ShowGrid") or whole.get("ShowGrid")) != "false")
    return Views(sheets, whole.get("ActiveTable") or None)


def _item(name: str, kind: str, value: object) -> str:
    return f'<config:config-item config:name="{name}" config:type="{kind}">{value}</config:config-item>'


def _ods_view(name: str, v: View) -> str:
    column, row = v.left + v.columns, v.top + v.rows
    values = (
        ("CursorPositionX", "int", column), ("CursorPositionY", "int", row),
        ("HorizontalSplitMode", "short", FROZEN if v.columns else 0), ("VerticalSplitMode", "short", FROZEN if v.rows else 0),
        ("HorizontalSplitPosition", "int", column if v.columns else 0), ("VerticalSplitPosition", "int", row if v.rows else 0),
        # El cuadro con el cursor: el de abajo a la derecha, o a la izquierda si no hay columnas fijas.
        ("ActiveSplitRange", "short", 3 if v.columns else 2),
        ("PositionLeft", "int", v.left), ("PositionRight", "int", column), ("PositionTop", "int", v.top), ("PositionBottom", "int", row),
        ("ZoomType", "short", 0), ("ZoomValue", "int", v.zoom), ("PageViewZoomValue", "int", 60), ("ShowGrid", "boolean", str(v.grid).lower()),
    )
    return f'<config:config-item-map-entry config:name={quoteattr(name)}>{"".join(_item(*i) for i in values)}</config:config-item-map-entry>'


def write_ods(path: Path, views: Views) -> None:
    with zipfile.ZipFile(path) as zf:
        settings = _text(zf, "settings.xml")
    opening = re.search(r'<config:config-item-set\b[^<>]*config:name="ooo:view-settings"[^<>]*(?<!/)>', settings)
    if opening is None or 'config:name="Views"' in settings:
        return
    active = _item("ActiveTable", "string", quoteattr(views.active)[1:-1]) if views.active else ""
    new = ('<config:config-item-map-indexed config:name="Views"><config:config-item-map-entry>' + _item("ViewId", "string", "view1")
           + '<config:config-item-map-named config:name="Tables">' + "".join(_ods_view(n, v) for n, v in views.sheets.items())
           + f"</config:config-item-map-named>{active}</config:config-item-map-entry></config:config-item-map-indexed>")
    end = settings.find("</config:config-item-set>", opening.end())
    _patch(path, {"settings.xml": lambda _: settings[:end] + new + settings[end:]}, whole=True)


def _with_view(head: str, v: View) -> str:
    view = _tag("sheetView").search(head)
    if view is None or view["end"]:
        return head
    p = view["p"]
    closing = head.find(f"</{p}sheetView>", view.end())
    if closing < 0:
        return head
    attrs = _with_attr(view["attrs"], "showGridLines", "1" if v.grid else "0")
    for name in ("zoomScale", "zoomScaleNormal"):
        attrs = _with_attr(attrs, name, str(v.zoom))
    inside = head[view.end():closing]
    if v.columns or v.rows:
        cell = f"{_letters(v.left + v.columns + 1)}{v.top + v.rows + 1}"
        attrs = _with_attr(attrs, "topLeftCell", f"{_letters(v.left + 1)}{v.top + 1}")
        corner = "bottomRight" if v.columns and v.rows else "topRight" if v.columns else "bottomLeft"
        split = "".join(f' {name}="{n}"' for name, n in (("xSplit", v.columns), ("ySplit", v.rows)) if n)
        inside = (f'<{p}pane{split} topLeftCell="{cell}" activePane="{corner}" state="frozen"/>'
                  f'<{p}selection pane="{corner}" activeCell="{cell}" sqref="{cell}"/>')
    return f"{head[:view.start()]}<{p}sheetView{attrs}>{inside}{head[closing:]}"


def write_xlsx(path: Path, views: Views) -> None:
    with zipfile.ZipFile(path) as zf:
        parts = {part: views.sheets[sheet.name] for part, sheet in _sheets(zf).items() if sheet.name in views.sheets}
    _patch(path, {part: lambda head, v=v: _with_view(head, v) for part, v in parts.items() if v != View()})


def _patch(path: Path, changes: dict, whole: bool = False) -> None:
    """Cambia el principio de esas partes (o enteras) y copia lo demás según se lee: una hoja puede pesar cientos de MB."""
    if not changes:
        return
    new = path.with_name(f"{path.name}.vista")
    with zipfile.ZipFile(path) as zf, zipfile.ZipFile(new, "w", compression=zipfile.ZIP_DEFLATED) as out:
        for info in zf.infolist():
            with zf.open(info) as source:
                # `info` conserva su orden y su compresión: el «mimetype» de un ODS va el primero y sin comprimir.
                target = zipfile.ZipInfo(info.filename, info.date_time)
                target.compress_type, target.external_attr = info.compress_type, info.external_attr
                with out.open(target, "w", force_zip64=info.file_size > 1 << 30) as dst:
                    if change := changes.get(info.filename):
                        head = source.read(-1 if whole else HEAD)
                        # El corte puede caer en medio de una letra: lo que sobra se escribe tal cual detrás.
                        text = head.decode("utf-8", "ignore")
                        rest = head[len(text.encode("utf-8")):]
                        dst.write(change(text).encode("utf-8") + rest)
                    shutil.copyfileobj(source, dst, 1 << 20)
    new.replace(path)


def keep_view(src: Path, produced: Path) -> None:
    """Pone en `produced` la vista que tenía `src`; cada uno es un XLSX o un ODS."""
    try:
        views = read_ods(src) if src.suffix == ".ods" else read_xlsx(src)
        if views.sheets:
            (write_ods if produced.suffix == ".ods" else write_xlsx)(produced, views)
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - la hoja convertida vale igual sin la vista
        log.warning("hoja sin la vista del original", exc_info=True)
