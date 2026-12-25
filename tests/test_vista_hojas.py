"""La vista de cada hoja (filas fijas, zoom, cuadrícula y hoja abierta) al pasar de Excel a ODS y al revés (D-475)."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import openpyxl
import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)

from tools.office.vista import View, Views, keep_view, read_ods, read_xlsx, write_ods, write_xlsx

CALC = shutil.which("soffice") and any(Path("/usr/lib/libreoffice/program").glob("libsclo.so"))
VIEWS = Views({
    "Enero": View(rows=1, zoom=80, grid=False),
    "Peña & <hijos> \"2\"": View(columns=1, rows=2),
    "Movida": View(columns=2, rows=3, left=2, top=10, zoom=150),
    "Solo columna": View(columns=1),
    "Normal": View(),
}, "Movida")


def _book(path: Path) -> Path:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, v in VIEWS.sheets.items():
        ws = wb.create_sheet(name)
        for i in range(40):
            ws.append([f"ñ{i}", *range(8)])
        ws.sheet_view.showGridLines, ws.sheet_view.zoomScale = v.grid, v.zoom
        if v.columns or v.rows:
            ws.freeze_panes = ws.cell(v.top + v.rows + 1, v.left + v.columns + 1)
            pane = ws.sheet_view.pane
            pane.xSplit, pane.ySplit = v.columns or None, v.rows or None
            if v.left or v.top:
                ws.sheet_view.topLeftCell = ws.cell(v.top + 1, v.left + 1).coordinate
    wb.active = list(VIEWS.sheets).index(VIEWS.active)
    wb.save(path)
    return path


ODS_SETTINGS = ('<?xml version="1.0" encoding="UTF-8"?><office:document-settings xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0" '
                'xmlns:ooo="http://openoffice.org/2004/office" xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"><office:settings>'
                '<config:config-item-set config:name="ooo:view-settings"><config:config-item config:name="VisibleAreaTop" config:type="int">0'
                '</config:config-item></config:config-item-set><config:config-item-set config:name="ooo:configuration-settings">'
                '</config:config-item-set></office:settings></office:document-settings>')


def _ods(path: Path, settings: str = ODS_SETTINGS) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.spreadsheet", zipfile.ZIP_STORED)
        zf.writestr("content.xml", "<x/>")
        zf.writestr("settings.xml", settings)
    return path


def test_the_view_is_read_from_a_workbook_and_written_in_an_ods(tmp_path):
    views = read_xlsx(_book(tmp_path / "a.xlsx"))
    assert views == VIEWS
    ods = _ods(tmp_path / "a.ods")
    write_ods(ods, views)
    assert read_ods(ods) == VIEWS
    with zipfile.ZipFile(ods) as zf:
        # El tipo del documento sigue el primero y sin comprimir: sin eso, otros programas no lo reconocen.
        first = zf.infolist()[0]
        assert (first.filename, first.compress_type) == ("mimetype", zipfile.ZIP_STORED) and zf.read("content.xml") == b"<x/>"
        before = zf.read("settings.xml")
    write_ods(ods, Views({"Otra": View(rows=9)}))  # si ya trae la suya, no se toca
    assert zipfile.ZipFile(ods).read("settings.xml") == before


def test_the_view_is_written_in_a_workbook_without_touching_the_cells(tmp_path):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in VIEWS.sheets:
        ws = wb.create_sheet(name)
        for i in range(3000):  # más que lo que se lee para cambiar la vista
            ws.append([f"ñandú {i}", i])
    wb.save(tmp_path / "b.xlsx")
    write_xlsx(tmp_path / "b.xlsx", VIEWS)
    assert read_xlsx(tmp_path / "b.xlsx").sheets == VIEWS.sheets
    new = openpyxl.load_workbook(tmp_path / "b.xlsx")
    assert [s.sheet_view.pane.topLeftCell if s.sheet_view.pane else None for s in new] == ["A2", "B3", "E14", "B1", None]
    for ws in new:
        assert ws.max_row == 3000 and ws["A3000"].value == "ñandú 2999" and ws["B1"].value == 0


def test_what_is_not_understood_is_left_alone(tmp_path):
    book = _book(tmp_path / "a.xlsx")
    for settings in ("<roto", ODS_SETTINGS, ODS_SETTINGS.replace("ooo:view-settings", "otra")):
        ods = _ods(tmp_path / "a.ods", settings)
        raw = book.read_bytes()
        keep_view(ods, book)
        assert book.read_bytes() == raw
    assert read_ods(_ods(tmp_path / "v.ods")) == Views({})
    ods = _ods(tmp_path / "s.ods", "<roto")
    raw = ods.read_bytes()
    keep_view(book, ods)
    assert ods.read_bytes() == raw


@pytest.mark.skipif(not CALC, reason="LibreOffice Calc no instalado (la CI lo instala)")
def test_frozen_rows_survive_excel_to_ods_and_back(make_ctx, tmp_path):
    book = _book(tmp_path / "libro.xlsx")
    [out] = run("xlsx-a-ods", make_ctx("xlsx-a-ods", [book]))
    assert read_ods(Path(out["path"])) == VIEWS
    ods = shutil.copyfile(out["path"], tmp_path / "libro.ods")
    [back] = run("ods-a-xlsx", make_ctx("ods-a-xlsx", [ods]))
    assert read_xlsx(Path(back["path"])) == VIEWS
    assert openpyxl.load_workbook(back["path"])["Enero"]["A3"].value == "ñ2"
