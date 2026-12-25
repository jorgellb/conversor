"""unir-excel (D-477): las hojas de varios libros en uno, sin que se mezcle nada de lo que se llama igual, o sus filas en una tabla."""
from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import openpyxl
import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill
from openpyxl.styles.colors import Color
from openpyxl.utils.datetime import CALENDAR_MAC_1904
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table

from core.errors import ErrorCode, ToolError
from tools.office.libros_excel import Maps, quoted

LO = Path("/usr/lib/libreoffice/program")
needs_lo = pytest.mark.skipif(not (shutil.which("soffice") and any(LO.glob("libsclo.so"))), reason="LibreOffice con Calc no instalado")
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def _book(path: Path, *sheets: tuple[str, list[list]], prepare=None) -> Path:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in sheets:
        ws = book.create_sheet(name)
        for row in rows:
            ws.append(row)
    if prepare:
        prepare(book)
    book.save(path)
    return path


def _patched(path: Path, part: str, change) -> Path:
    """El mismo archivo con una parte cambiada."""
    with zipfile.ZipFile(path) as zf:
        parts = {i.filename: zf.read(i) for i in zf.infolist()}
    parts[part] = change(parts[part].decode()).encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in parts.items():
            out.writestr(name, data)
    return path


def _shared(path: Path, extra: str = "") -> Path:
    """El mismo libro con los textos aparte, como los guarda Excel."""
    texts: list[str] = []

    def out(m: re.Match) -> str:
        texts.append(m[2])
        return f'<c{m[1]}t="s"><v>{len(texts) - 1}</v></c>'

    with zipfile.ZipFile(path) as zf:
        parts = {i.filename: zf.read(i).decode() if i.filename.endswith((".xml", ".rels")) else zf.read(i) for i in zf.infolist()}
    for name in [n for n in parts if n.startswith("xl/worksheets/sheet")]:
        parts[name] = re.sub(r'<c([^>]*)t="inlineStr"><is>(.*?)</is></c>', out, parts[name])
    assert texts
    parts["xl/sharedStrings.xml"] = f'<?xml version="1.0"?>{extra}<sst xmlns="{MAIN}">{"".join(f"<si>{t}</si>" for t in texts)}</sst>'
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(
        "</Types>", '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')
    parts["xl/_rels/workbook.xml.rels"] = parts["xl/_rels/workbook.xml.rels"].replace(
        "</Relationships>", '<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
        'Target="sharedStrings.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as book:
        for name, data in parts.items():
            book.writestr(name, data)
    return path


def _merge(make_ctx, *paths: Path, **options) -> tuple[Path, str | None]:  # noqa: F811
    [out] = run("unir-excel", make_ctx("unir-excel", list(paths), options))
    return Path(out["path"]), out["note"]


def _rows(path: Path, sheet: str) -> list[list]:
    return [list(r) for r in openpyxl.load_workbook(path, data_only=True)[sheet].iter_rows(values_only=True)]


# --- Cada hoja en su pestaña ------------------------------------------------------------------------------------------


def test_las_hojas_de_todos_en_orden_y_con_nombres_que_dicen_algo(tmp_path, make_ctx):  # noqa: F811
    def marked(book):
        book.active.sheet_view.tabSelected = True

    enero = _book(tmp_path / "enero.xlsx", ("Hoja1", [["a", 1]]), prepare=marked)
    febrero = _book(tmp_path / "febrero.xlsx", ("Hoja1", [["b", 2]]), prepare=marked)
    otro = _book(tmp_path / "otro.xlsx", ("Ventas", [["c", 3]]), ("Notas", [["d", 4]]), prepare=marked)
    mas = _book(tmp_path / "mas.xlsx", ("ventas", [["e", 5]]), prepare=marked)
    path, note = _merge(make_ctx, enero, febrero, otro, mas)
    book = openpyxl.load_workbook(path)
    assert book.sheetnames == ["enero", "febrero", "Ventas", "Notas", "ventas (2)"]  # Excel no distingue mayúsculas
    assert [ws["B1"].value for ws in book] == [1, 2, 3, 4, 5] and note is None
    assert [ws["A1"].value for ws in book] == ["a", "b", "c", "d", "e"]
    # Con dos hojas marcadas, lo que se escribe en una se escribe en las dos.
    assert [bool(ws.sheet_view.tabSelected) for ws in book] == [True, False, False, False, False]


def test_un_nombre_largo_o_con_signos_cabe_en_la_pestana(tmp_path, make_ctx):  # noqa: F811
    a = _book(tmp_path / "Informe de ventas del primer trimestre de 2026.xlsx", ("Sheet1", [[1]]))
    b = _book(tmp_path / "[copia] Informe de ventas del primer trimestre.xlsx", ("Sheet1", [["=Sheet1!B1"]]))
    path, _ = _merge(make_ctx, a, b)
    book = openpyxl.load_workbook(path)
    assert book.sheetnames == ["Informe de ventas del primer tr", "_copia_ Informe de ventas del p"]
    assert book.worksheets[1]["A1"].value == "='_copia_ Informe de ventas del p'!B1"


def test_las_formulas_siguen_apuntando_a_su_hoja(tmp_path, make_ctx):  # noqa: F811
    def names(book):
        book.defined_names["iva"] = DefinedName("iva", attr_text="Datos!$B$1")
        book["Total"].print_title_rows = "1:1"

    rows = ("Datos", [["x", 21], ["Datos!B1", 5]]), ("Total", [["=SUM(Datos!B1:B2)*iva", '="Datos!B1"&Datos!A1', "='Datos'!A2"]])
    a, b = (_book(tmp_path / f"{n}.xlsx", *rows, prepare=names) for n in "ab")
    path, _ = _merge(make_ctx, a, b)
    book = openpyxl.load_workbook(path)
    assert book.sheetnames == ["Datos", "Total", "Datos (2)", "Total (2)"]
    assert book["Total"]["A1"].value == "=SUM(Datos!B1:B2)*iva"
    # Lo que va entre comillas dobles es un texto y no se toca.
    assert [c.value for c in book["Total (2)"][1]] == ["=SUM('Datos (2)'!B1:B2)*iva_2", "=\"Datos!B1\"&'Datos (2)'!A1", "='Datos (2)'!A2"]
    assert {n: d.attr_text for n, d in book.defined_names.items()} == {"iva": "Datos!$B$1", "iva_2": "'Datos (2)'!$B$1"}
    assert book["Total (2)"].print_title_rows == "$1:$1" and book["Datos (2)"].print_title_rows is None


@pytest.mark.parametrize(("before", "after"), [
    ("Hoja1!A1+Hoja10!A1", "'enero 26'!A1+Hoja10!A1"),
    ("SUM(Hoja1:Hoja3!A1)", "SUM('enero 26:Hoja3'!A1)"),
    ("[1]Hoja1!A1+'[1]Hoja1'!B1", "[3]Hoja1!A1+'[3]Hoja1'!B1"),  # la Hoja1 de otro libro
    ("['file:///c/x.xlsx']Hoja1!A1", "['file:///c/x.xlsx']Hoja1!A1"),
    ("[1]!tasa*tasa+[1]Hoja1!tasa+tasa", "[3]!tasa*tasa_2+[3]Hoja1!tasa+tasa_2"),
    ("Tabla1[[#This Row],[tasa]]*Tabla1[tasa]", "Tabla4[[#This Row],[tasa]]*Tabla4[tasa]"),
    ("tasa(1)+mitasa+tasa.b", "tasa(1)+mitasa+tasa.b"),
    ("IF(A1=\"Hoja1!A1\",\"tasa\",tasa)", "IF(A1=\"Hoja1!A1\",\"tasa\",tasa_2)"),
    ("'L''any'!A1", "'L''any 2'!A1"),
])
def test_cambios_en_una_formula(before, after):
    m = Maps(sheets={"hoja1": "enero 26", "l'any": "L'any 2"}, names={"tasa": "tasa_2", "tabla1": "Tabla4"}, books={"1": "3"})
    assert m.formula(before) == after


@pytest.mark.parametrize(("name", "written"), [("Ventas", "Ventas!"), ("Año_2", "Año_2!"), ("2026", "'2026'!"), ("A1", "'A1'!"), ("R1C1", "'R1C1'!"),
                                               ("de todo", "'de todo'!"), ("L'any", "'L''any'!")])
def test_un_nombre_que_parece_otra_cosa_va_entre_comillas(name, written):
    assert quoted(name) == written


def test_cada_celda_conserva_su_aspecto(tmp_path, make_ctx):  # noqa: F811
    def look(color: str, size: int, code: str):
        def prepare(book):
            c = book.active["A1"]
            c.font, c.fill, c.number_format = Font(name="Georgia", size=size, bold=True, color=color), PatternFill("solid", fgColor=color), code
        return prepare

    a = _book(tmp_path / "a.xlsx", ("Uno", [[1234.5]]), prepare=look("FF0000FF", 9, '#,##0.00 "€"'))
    b = _book(tmp_path / "b.xlsx", ("Dos", [[1234.5, "sin nada"]]), prepare=look("FF00AA00", 14, '#,##0.0 "kg"'))
    path, _ = _merge(make_ctx, a, b)
    book = openpyxl.load_workbook(path)
    for sheet, color, size, code in (("Uno", "FF0000FF", 9, '#,##0.00 "€"'), ("Dos", "FF00AA00", 14, '#,##0.0 "kg"')):
        c = book[sheet]["A1"]
        assert (c.font.name, c.font.sz, c.font.b, c.font.color.rgb, c.fill.fgColor.rgb, c.number_format) == ("Georgia", size, True, color, color, code)
    assert book["Dos"]["B1"].font.name == "Calibri" and not book["Dos"]["B1"].font.b


def test_los_colores_del_tema_no_cambian(tmp_path, make_ctx):  # noqa: F811
    def themed(book):
        book.active["A1"].fill = PatternFill("solid", fgColor=Color(theme=4))
        book.active["B1"].fill = PatternFill("solid", fgColor=Color(theme=4, tint=-0.5))

    a, b = (_book(tmp_path / f"{n}.xlsx", (n, [[1, 2]]), prepare=themed) for n in "ab")
    _patched(b, "xl/theme/theme1.xml", lambda t: re.sub(r"(<a:accent1>\s*<a:srgbClr val=\")\w+", r"\g<1>FF0000", t))
    book = openpyxl.load_workbook(_merge(make_ctx, a, b)[0])
    assert book["a"]["A1"].fill.fgColor.theme == 4
    assert [book["b"][c].fill.fgColor.rgb for c in ("A1", "B1")] == ["FFFF0000", "FF800000"]


def test_sin_estilo_normal_en_el_primero_no_se_cuela_el_del_segundo(tmp_path, make_ctx):  # noqa: F811
    a, b = _book(tmp_path / "a.xlsx", ("a", [[1]])), _book(tmp_path / "b.xlsx", ("b", [[1]]))
    _patched(a, "xl/styles.xml", lambda s: re.sub(r"<cellStyles.*?</cellStyles>", "", s, flags=re.S))
    # El nombre de los estilos de serie va en el idioma de cada Excel.
    _patched(b, "xl/styles.xml", lambda s: s.replace('name="Normal"', 'name="Обычный"').replace('<name val="Calibri"', '<name val="Verdana"'))
    path, _ = _merge(make_ctx, a, b)
    styles = zipfile.ZipFile(path).read("xl/styles.xml").decode()
    assert re.findall(r'<cellStyle [^>]*name="([^"]*)"', styles) == ["Normal"]
    book = openpyxl.load_workbook(path)
    assert (book["a"]["A1"].font.name, book["b"]["A1"].font.name) == ("Calibri", "Verdana")


def test_las_columnas_miden_lo_mismo_con_otra_letra_de_base(tmp_path, make_ctx):  # noqa: F811
    """El ancho se guarda en cifras de la letra «Normal»: con Verdana una cifra mide 8 píxeles, y con Calibri, 7."""
    def wide(book):
        book.active.column_dimensions["A"].width = 21

    a, b = (_book(tmp_path / f"{n}.xlsx", (n, [[1]]), prepare=wide) for n in "ab")
    _patched(b, "xl/styles.xml", lambda s: s.replace('<name val="Calibri"', '<name val="Verdana"').replace('<sz val="11"', '<sz val="10"'))
    book = openpyxl.load_workbook(_merge(make_ctx, a, b)[0])
    assert book["a"].column_dimensions["A"].width == 21 and book["b"].column_dimensions["A"].width == 24
    assert book["b"].sheet_format.defaultColWidth == pytest.approx(72 / 7) and book["a"].sheet_format.defaultColWidth is None


def test_las_fechas_de_un_excel_de_mac_no_se_mueven_cuatro_anos(tmp_path, make_ctx):  # noqa: F811
    def mac(book):
        book.epoch = CALENDAR_MAC_1904

    day = dt.datetime(2026, 3, 14, 9, 30)
    a = _book(tmp_path / "a.xlsx", ("a", [[day, 100]]))
    b = _book(tmp_path / "b.xlsx", ("b", [[day, 100]]), prepare=mac)
    for first, second in ((a, b), (b, a)):
        path, _ = _merge(make_ctx, first, second)
        assert [_rows(path, n) for n in "ab"] == [[[day, 100]], [[day, 100]]]


def test_tablas_graficos_y_reglas_van_con_su_hoja(tmp_path, make_ctx):  # noqa: F811
    def rich(book):
        ws = book.active
        ws.add_table(Table(displayName="Ventas", ref="A1:B3"))
        chart = BarChart()
        chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
        ws.add_chart(chart, "D2")
        ws.conditional_formatting.add("B2:B3", CellIsRule(operator="greaterThan", formula=["Datos!$B$2"], fill=PatternFill(bgColor="FFFF0000")))
        rule = DataValidation(type="list", formula1="Datos!$A$2:$A$3")
        ws.add_data_validation(rule)
        rule.add("C2")
        ws["C3"] = "=SUM(Ventas[total])"
        ws["C1"].hyperlink = "#Datos!A1"
        ws.freeze_panes = "A2"

    a, b = (_book(tmp_path / f"{n}.xlsx", ("Datos", [["mes", "total"], ["ene", 1], ["feb", 2]]), prepare=rich) for n in "ab")
    _patched(b, "xl/styles.xml", lambda s: s.replace("FFFF0000", "FF00FF00"))
    path, _ = _merge(make_ctx, a, b)
    book = openpyxl.load_workbook(path)
    ws = book["Datos (2)"]
    assert list(book["Datos"].tables) == ["Ventas"] and list(ws.tables) == ["Ventas_2"] and ws["C3"].value == "=SUM(Ventas_2[total])"
    assert {t.id for s in book for t in s.tables.values()} == {1, 2}
    [rule] = [r for rules in ws.conditional_formatting for r in rules.rules]
    assert rule.formula == ["'Datos (2)'!$B$2"] and rule.dxf.fill.bgColor.rgb == "FF00FF00"
    assert ws.data_validations.dataValidation[0].formula1 == "'Datos (2)'!$A$2:$A$3"
    assert ws["C1"].hyperlink.location in ("'Datos (2)'!A1", None) and ws.freeze_panes == "A2"
    assert ws._charts[0].series[0].val.numRef.f == "'Datos (2)'!$B$2:$B$3" and book["Datos"]._charts[0].series[0].val.numRef.f == "'Datos'!$B$2:$B$3"


def test_una_formula_compartida_no_pierde_su_resultado(tmp_path, make_ctx):  # noqa: F811
    a, b = _book(tmp_path / "a.xlsx", ("a", [["uno"]])), _book(tmp_path / "b.xlsx", ("b", [[1, 2], [3, 4]]))
    _patched(b, "xl/worksheets/sheet1.xml", lambda s: re.sub(
        r"<sheetData>.*</sheetData>", '<sheetData><row r="1"><c r="A1"><f t="shared" ref="A1:A2" si="0">b!C1*2</f><v>8</v></c></row>'
        '<row r="2"><c r="A2"><f t="shared" si="0"/><v>10</v></c><c r="B2" t="str"><f>"x"&amp;"y"</f><v>xy</v></c></row></sheetData>', s, flags=re.S))
    path, _ = _merge(make_ctx, a, b)
    assert _rows(path, "b") == [[8, None], [10, "xy"]]


def test_los_textos_compartidos_se_numeran_de_corrido(tmp_path, make_ctx):  # noqa: F811
    a, b, c = (_book(tmp_path / f"{n}.xlsx", (n, [[f"{n} uno", 1], [f"{n} dos", 2]])) for n in "abc")
    for first, second, third in ((a, _shared(b), c), (b, _shared(c), a)):
        path, _ = _merge(make_ctx, first, second, third)
        assert b'fullCalcOnLoad="1"' in zipfile.ZipFile(path).read("xl/workbook.xml")
        assert [_rows(path, n) for n in "abc"] == [[[f"{n} uno", 1], [f"{n} dos", 2]] for n in "abc"]


def test_una_hoja_con_prefijos(tmp_path, make_ctx):  # noqa: F811
    """SAP y los informes de SQL Server escriben «x:row» en lugar de «row»."""
    def prefixed(xml: str) -> str:
        return re.sub(r"<(/?)(?=\w)(?!\?)", r"<\1x:", xml).replace(f'xmlns="{MAIN}"', f'xmlns:x="{MAIN}"')

    a = _book(tmp_path / "a.xlsx", ("Hoja1", [["uno", 1]]))
    b = _book(tmp_path / "b.xlsx", ("Hoja1", [["dos", 2], ["=Hoja1!B1", 3]]), prepare=lambda k: setattr(k.active["B1"], "font", Font(bold=True)))
    _shared(b)
    for part in ("xl/worksheets/sheet1.xml", "xl/sharedStrings.xml", "xl/styles.xml"):
        _patched(b, part, prefixed)
    path, _ = _merge(make_ctx, a, b)
    book = openpyxl.load_workbook(path)
    assert [[c.value for c in r] for r in book["b"]] == [["dos", 2], ["=b!B1", 3]] and book["b"]["B1"].font.b


# --- Una sola tabla ---------------------------------------------------------------------------------------------------


def test_las_filas_se_juntan_por_el_titulo_de_la_columna(tmp_path, make_ctx):  # noqa: F811
    a = _book(tmp_path / "enero.xlsx", ("Hoja1", [["Cliente", "Importe"], ["Ana", 10], [None, None], ["Luis", 20]]))
    b = _book(tmp_path / "febrero.xlsx", ("Hoja1", [["importe ", "CLIENTE", "Nota"], [30, "Eva", "=no es fórmula"]]))
    book = openpyxl.load_workbook(b)
    book.active["C2"].data_type = "s"
    book.save(b)
    path, note = _merge(make_ctx, a, b, resultado="tabla")
    assert openpyxl.load_workbook(path).sheetnames == ["Datos"]
    ws = openpyxl.load_workbook(path)["Datos"]
    assert [[c.value for c in r] for r in ws] == [["Cliente", "Importe", "Nota", "Archivo"], ["Ana", 10, None, "enero"], ["Luis", 20, None, "enero"],
                                                  ["Eva", 30, "=no es fórmula", "febrero"]]
    assert ws["C4"].data_type == "s" and ws["A1"].font.b and ws.freeze_panes == "A2" and ws.auto_filter.ref == "A1:D4"
    assert note == "3 filas de 2 hojas. No están en todas las hojas estas columnas, que en las demás quedan vacías: «Nota»."


def test_la_tabla_conserva_formatos_fechas_y_ceros(tmp_path, make_ctx):  # noqa: F811
    def formats(book):
        ws = book.active
        ws["A2"].number_format, ws["B2"].number_format, ws["C2"].number_format = "00000", "dd/mm/yyyy", '#,##0.00 "€"'

    a, b = (_book(tmp_path / f"{n}.xlsx", ("H", [["cp", "día", "total"], [8001, dt.datetime(2026, 2, 3), 1.5]]), prepare=formats) for n in "ab")
    ws = openpyxl.load_workbook(_merge(make_ctx, a, b, resultado="tabla", origen=False)[0])["Datos"]
    assert [[c.value for c in r] for r in ws][2] == [8001, dt.datetime(2026, 2, 3), 1.5]
    assert [c.number_format for c in ws[3]] == ["00000", "dd/mm/yyyy", '#,##0.00 "€"']


def test_la_tabla_usa_la_hoja_abierta_o_todas(tmp_path, make_ctx):  # noqa: F811
    def second(book):
        book.active = 1

    a = _book(tmp_path / "a.xlsx", ("Notas", [["k"], ["no"]]), ("Ene", [["k"], [1]]), prepare=second)
    b = _book(tmp_path / "b.xlsx", ("Feb", [["k"], [2]]), ("Vacía", []))
    path, note = _merge(make_ctx, a, b, resultado="tabla")
    assert _rows(path, "Datos") == [["k", "Archivo"], [1, "a"], [2, "b"]]
    assert note == "2 filas de 2 hojas. De cada libro se ha usado la hoja que estaba abierta; quedan fuera 2: «a › Notas», «b › Vacía»."
    path, note = _merge(make_ctx, a, b, resultado="tabla", hojas="todas")
    assert _rows(path, "Datos") == [["k", "Archivo", "Hoja"], ["no", "a", "Notas"], [1, "a", "Ene"], [2, "b", "Feb"]] and note == "3 filas de 3 hojas."


def test_la_tabla_salta_lo_que_hay_encima_de_los_titulos(tmp_path, make_ctx):  # noqa: F811
    a = _book(tmp_path / "banco.xlsx", ("H", [["Extracto de cuenta"], [], ["Fecha", "Concepto", "Importe"], ["01/02", "Luz", -40], ["02/02", "Gas", -30]]))
    b = _book(tmp_path / "otro.xlsx", ("H", [["Fecha", "Concepto", "Importe"], ["03/02", "Agua", -20]]))
    path, note = _merge(make_ctx, a, b, resultado="tabla", origen=False)
    assert _rows(path, "Datos") == [["Fecha", "Concepto", "Importe"], ["01/02", "Luz", -40], ["02/02", "Gas", -30], ["03/02", "Agua", -20]]
    assert "encima de los títulos" in note and "«banco»" in note


def test_sin_titulos_las_columnas_van_por_su_sitio(tmp_path, make_ctx):  # noqa: F811
    a, b = _book(tmp_path / "a.xlsx", ("H", [["Ana", 1], ["Luis", 2]])), _book(tmp_path / "b.xlsx", ("H", [["Eva", 3, "x"]]))
    path, note = _merge(make_ctx, a, b, resultado="tabla", encabezado=False, origen=False)
    assert _rows(path, "Datos") == [["Ana", 1, None], ["Luis", 2, None], ["Eva", 3, "x"]] and note == "3 filas de 2 hojas."


def test_dos_columnas_con_el_mismo_titulo_no_se_pisan(tmp_path, make_ctx):  # noqa: F811
    a, b = (_book(tmp_path / f"{n}.xlsx", ("H", [["id", "valor", "valor"], [1, 2, 3]])) for n in "ab")
    assert _rows(_merge(make_ctx, a, b, resultado="tabla", origen=False)[0], "Datos") == [["id", "valor", "valor"], [1, 2, 3], [1, 2, 3]]


def test_una_columna_sin_titulo_que_empieza_tarde_no_se_pierde(tmp_path, make_ctx):  # noqa: F811
    a = _book(tmp_path / "a.xlsx", ("H", [["x"], *([i] for i in range(700)), [700, "aviso"]]))
    b = _book(tmp_path / "b.xlsx", ("H", [["x", "y"], [1, 2]]))
    rows = _rows(_merge(make_ctx, a, b, resultado="tabla", origen=False)[0], "Datos")
    assert rows[0] == ["x", None, "y"] and rows[701] == [700, "aviso", None] and rows[702] == [1, None, 2]


def test_la_tabla_avisa_de_las_formulas_sin_resultado(tmp_path, make_ctx):  # noqa: F811
    a, b = (_book(tmp_path / f"{n}.xlsx", ("H", [["x", "doble"], [1, "=A2*2"]])) for n in "ab")
    path, note = _merge(make_ctx, a, b, resultado="tabla", origen=False)
    assert _rows(path, "Datos")[1:] == [[1, None], [1, None]] and "2 fórmula(s) sin su resultado" in note


# --- Otros formatos y errores -----------------------------------------------------------------------------------------


def test_un_csv_entra_como_una_hoja_mas(tmp_path, make_ctx):  # noqa: F811
    a = _book(tmp_path / "a.xlsx", ("Hoja1", [["nombre", "importe"], ["Ana", 10]]))
    b = tmp_path / "marzo.csv"
    b.write_bytes("nombre;importe\r\nBegoña;1.234,50\r\n".encode("cp1252"))
    path, _ = _merge(make_ctx, a, b)
    assert openpyxl.load_workbook(path).sheetnames == ["a", "marzo"] and _rows(path, "marzo") == [["nombre", "importe"], ["Begoña", 1234.5]]
    path, _ = _merge(make_ctx, b, a, resultado="tabla")
    assert _rows(path, "Datos") == [["nombre", "importe", "Archivo"], ["Begoña", 1234.5, "marzo"], ["Ana", 10, "a"]]


@needs_lo
def test_ods_y_xls_con_su_vista_y_las_cuentas_salen(tmp_path, make_ctx):  # noqa: F811
    def frozen(book):
        book["Datos"].freeze_panes = "A2"

    a = _book(tmp_path / "a.xlsx", ("Datos", [["x"], [5]]), ("Suma", [["=Datos!A2*2"]]), prepare=frozen)
    b = _book(tmp_path / "b.xlsx", ("Datos", [["x"], [7]]), ("Suma", [["=Datos!A2*2"]]), prepare=frozen)
    shutil.copyfile(run("xlsx-a-ods", make_ctx("xlsx-a-ods", [b]))[0]["path"], tmp_path / "b.ods")
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to", "xls", "--outdir", str(tmp_path), str(b)],
                   check=True, capture_output=True, timeout=120)
    for ext in ("ods", "xls"):
        path, _ = _merge(make_ctx, a, tmp_path / f"b.{ext}")
        book = openpyxl.load_workbook(path)
        assert book.sheetnames == ["Datos", "Suma", "Datos (2)", "Suma (2)"] and (ext == "xls" or book["Datos (2)"].freeze_panes == "A2")
        # Se calcula de nuevo, para ver que cada fórmula mira a su hoja.
        subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to",
                        "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,true,false,false,false,-1", "--outdir", str(tmp_path / ext), str(path)],
                       check=True, capture_output=True, timeout=120)
        assert [(tmp_path / ext / f"libros-unidos-{n}.csv").read_text().strip() for n in ("Suma", "Suma (2)")] == ["10", "14"]


def test_hace_falta_mas_de_un_libro(tmp_path, make_ctx):  # noqa: F811
    with pytest.raises(ToolError) as e:
        _merge(make_ctx, _book(tmp_path / "a.xlsx", ("a", [[1]])))
    assert e.value.code == ErrorCode.INVALID_OPTIONS and e.value.detail == "merge_one"


def test_un_libro_danado_dice_cual_es(tmp_path, make_ctx):  # noqa: F811
    a, b = _book(tmp_path / "a.xlsx", ("a", [["x"]])), _book(tmp_path / "roto.xlsx", ("b", [["y"]]))
    _shared(b, '<!DOCTYPE sst [<!ENTITY a "b">]>')
    with pytest.raises(ToolError) as e:
        _merge(make_ctx, a, b)
    assert e.value.code == ErrorCode.CORRUPT_FILE and "roto.xlsx" in e.value.detail


def test_demasiados_estilos_y_dibujos_no_llenan_la_memoria(tmp_path, make_ctx, monkeypatch):  # noqa: F811
    monkeypatch.setattr("tools.office.unir_excel.MAX_XML", 1000)
    with pytest.raises(ToolError) as e:
        _merge(make_ctx, *(_book(tmp_path / f"{n}.xlsx", (n, [[1]])) for n in "ab"))
    assert e.value.code == ErrorCode.LIMIT_EXCEEDED and e.value.detail == "merge_text"
