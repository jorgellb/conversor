"""dividir-excel (D-484): cada hoja en su libro o las filas de una repartidas, sin que viaje nada de lo que se queda fuera."""
from __future__ import annotations

import re
import subprocess
import zipfile
from pathlib import Path

import openpyxl
import pytest
from contexto import make_ctx, run  # noqa: F401  (fixture)
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Font, PatternFill
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table
from test_unir_excel import _book, _patched, _shared, needs_lo

from core.errors import ErrorCode, ToolError, message

RED = PatternFill("solid", bgColor="FFFF0000")
SALES = [["Pedido", "Provincia", "Importe"], ["001", "Cádiz", 10], ["002", "Lugo", 20], ["003", "Cádiz ", 30], ["004", None, 40], ["005", "lugo", 50]]


def _split(make_ctx, path: Path, **options) -> tuple[dict[str, Path], str]:  # noqa: F811
    out = run("dividir-excel", make_ctx("dividir-excel", [path], options))
    return {o["name"]: Path(o["path"]) for o in out if not o["name"].endswith(".zip")}, out[0]["note"]


def _values(path: Path) -> list[list]:
    [ws] = openpyxl.load_workbook(path, data_only=True).worksheets
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _sheet(path: Path):
    [ws] = openpyxl.load_workbook(path).worksheets
    return ws


def _inside(path: Path) -> str:
    """Todo lo que lleva el archivo, junto."""
    with zipfile.ZipFile(path) as zf:
        return "\n".join(zf.read(n).decode("utf-8", "replace") for n in zf.namelist())


def _solved(path: Path, sheet: int, **results) -> Path:
    """El mismo libro con el resultado de sus fórmulas guardado, como lo deja Excel."""
    def change(xml: str) -> str:
        for cell, value in results.items():
            xml, n = re.subn(rf'(<c r="{cell}"[^>]*>)(<f[^>]*>[^<]*</f>)<v ?/>|(<c r="{cell}"[^>]*>)(<f[^>]*>[^<]*</f>)<v></v>',
                             lambda m, v=value: f"{m[1] or m[3]}{m[2] or m[4]}<v>{v}</v>", xml)
            assert n == 1, cell
        return xml

    return _patched(path, f"xl/worksheets/sheet{sheet}.xml", change)


# --- Cada hoja en su archivo ------------------------------------------------------------------------------------------


def test_cada_hoja_en_su_archivo_con_su_aspecto(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        ws = book["Enero"]
        ws["A1"].font, ws.column_dimensions["A"].width, ws.freeze_panes = Font(bold=True), 33, "A2"
        book["Clave"].sheet_state = "hidden"
        book.active = 1

    path = _shared(_book(tmp_path / "ventas.xlsx", ("Enero", [["Total", 1]]), ("Feb/Mar".replace("/", "-"), [["Total", 2]]), ("Clave", [["secreto", 3]]),
                         ("Vacía", []), prepare=prepare))
    files, note = _split(make_ctx, path)
    assert list(files) == ["ventas-Enero.xlsx", "ventas-Feb-Mar.xlsx"]
    assert note == "2 hojas, cada una en su archivo. Las hojas ocultas no se han incluido: «Clave». Las hojas vacías no se han incluido: «Vacía»."
    assert [_values(f) for f in files.values()] == [[["Total", 1]], [["Total", 2]]]
    ws = _sheet(files["ventas-Enero.xlsx"])
    assert (ws.title, ws["A1"].font.b, ws.column_dimensions["A"].width, ws.freeze_panes) == ("Enero", True, 33, "A2")


def test_nada_de_las_otras_hojas_va_escondido(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        book.defined_names["Sueldos"] = DefinedName("Sueldos", attr_text="Nóminas!$A$1:$B$2")
        book.defined_names["Tipo"] = DefinedName("Tipo", attr_text="Tarifa!$B$1")
        book["Nóminas"].add_table(Table(displayName="TablaSueldos", ref="A1:B2"))
        book["Nóminas"]["A2"].comment = Comment("despedir en marzo", "Jefatura")

    path = _shared(_book(tmp_path / "empresa.xlsx", ("Tarifa", [["IVA", 21], ["Pan", 1]]), ("Nóminas", [["Nombre", "Sueldo"], ["Carmen Ruiz", 51234]]), prepare=prepare))
    files, _ = _split(make_ctx, path)
    inside = _inside(files["empresa-Tarifa.xlsx"])
    for secret in ("Carmen", "51234", "Nóminas", "N&#243;minas", "Sueldo", "despedir", "Jefatura"):
        assert secret not in inside, secret
    assert set(openpyxl.load_workbook(files["empresa-Tarifa.xlsx"]).defined_names) == {"Tipo"}
    other = openpyxl.load_workbook(files["empresa-Nóminas.xlsx"])
    assert set(other.defined_names) == {"Sueldos"} and other["Nóminas"].tables["TablaSueldos"].ref == "A1:B2"
    assert other["Nóminas"]["A2"].comment.text == "despedir en marzo"


def test_una_formula_que_usa_otra_hoja_se_queda_con_su_resultado(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        lists = DataValidation(type="list", formula1="Datos!$A$1:$A$2")
        own = DataValidation(type="list", formula1='"sí,no"')
        lists.add("C1")
        own.add("C2")
        book["Resumen"].add_data_validation(lists)
        book["Resumen"].add_data_validation(own)

    path = _book(tmp_path / "a.xlsx", ("Resumen", [["=Datos!B1*2", "=A1+1", "x"], ['=INDIRECT("Datos!B"&1)', "=Datos!B1&\"€\"", "y"]]),
                 ("Datos", [["uno", 5], ["dos", "=B1"]]), prepare=prepare)
    path = _patched(_solved(path, 1, A1=10, B1=11, A2=5), "xl/worksheets/sheet1.xml",
                    lambda s: re.sub(r'<c r="B2"([^>]*)>(<f>[^<]*</f>)(?:<v ?/>|<v></v>)', r'<c r="B2"\1 t="str">\2<v>5€</v>', s))
    files, note = _split(make_ctx, path)
    ws = _sheet(files["a-Resumen.xlsx"])
    assert [ws[c].value for c in ("A1", "B1", "A2", "B2")] == [10, "=A1+1", 5, "5€"], "la que solo usa su hoja sigue siendo una fórmula"
    assert [d.formula1 for d in ws.data_validations.dataValidation] == ['"sí,no"']
    assert "3 fórmula(s) que usaban otras hojas llevan su resultado." in note and "1 lista(s) desplegable(s)" in note
    assert _sheet(files["a-Datos.xlsx"])["B2"].value == "=B1"


def test_un_grafico_con_datos_de_otra_hoja_no_se_queda_en_blanco(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        for where in ("Panel", "Datos"):
            chart = BarChart()
            chart.add_data(Reference(book["Datos"], min_col=2, min_row=1, max_row=3), titles_from_data=True)
            book[where].add_chart(chart, "D2")

    path = _book(tmp_path / "a.xlsx", ("Panel", [["Panel"]]), ("Datos", [["Mes", "Ventas"], ["ene", 7], ["feb", 9]]), prepare=prepare)
    cache = '<c:numCache xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:ptCount val="2"/><c:pt idx="0"><c:v>7</c:v></c:pt><c:pt idx="1"><c:v>9</c:v></c:pt></c:numCache>'
    with zipfile.ZipFile(path) as zf:
        p = "c:" if "<c:chartSpace" in zf.read("xl/charts/chart1.xml").decode() else ""
    path = _patched(path, "xl/charts/chart1.xml", lambda s: s.replace(f"</{p}f></{p}numRef>", f"</{p}f>{cache}</{p}numRef>"))
    files, _ = _split(make_ctx, path)
    panel, data = _inside(files["a-Panel.xlsx"]), _inside(files["a-Datos.xlsx"])
    assert "numLit" in panel and "numRef" not in panel and "Datos" not in panel and re.search(r"<(?:c:)?v>9</", panel)
    assert "numRef" in data and "'Datos'!$B$2:$B$3" in data


def test_una_sola_hoja_no_se_puede_dividir_por_hojas(tmp_path, make_ctx):  # noqa: F811
    for sheets, detail in (((("Datos", [[1]]), ("Nada", [])), "split_one_sheet"), ((("Nada", []),), "split_empty")):
        with pytest.raises(ToolError) as err:
            _split(make_ctx, _book(tmp_path / "a.xlsx", *sheets))
        assert err.value.detail == detail and message(err.value.code, "es", detail)


# --- Las filas de una hoja --------------------------------------------------------------------------------------------


def test_cada_tantas_filas_con_los_titulos_y_el_formato(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        ws = book.active
        ws["A1"].font, ws["C5"].number_format, ws.row_dimensions[5].height, ws.column_dimensions["B"].width = Font(bold=True), '0.00 "€"', 40, 25

    path = _shared(_book(tmp_path / "pedidos.xlsx", ("Hoja1", [*SALES, [None, "", None]]), prepare=prepare))
    files, note = _split(make_ctx, path, modo="filas", filas=2)
    assert list(files) == ["pedidos-1.xlsx", "pedidos-2.xlsx", "pedidos-3.xlsx"] and note == "5 filas repartidas en 3 archivos."
    assert [_values(f) for f in files.values()] == [SALES[:3], [SALES[0], *SALES[3:5]], [SALES[0], SALES[5]]]
    ws = _sheet(files["pedidos-2.xlsx"])
    assert (ws["A1"].font.b, ws["C3"].number_format, ws.row_dimensions[3].height, ws.column_dimensions["B"].width) == (True, '0.00 "€"', 40, 25)


@pytest.mark.parametrize("wanted", ["Provincia", "B", "2"])
def test_un_archivo_por_cada_valor(tmp_path, make_ctx, wanted):  # noqa: F811
    files, note = _split(make_ctx, _book(tmp_path / "p.xlsx", ("Hoja1", SALES)), modo="columna", columna=wanted)
    assert {n: [r[0] for r in _values(f)[1:]] for n, f in files.items()} == {
        "p-Cádiz.xlsx": ["001", "003"], "p-Lugo.xlsx": ["002", "005"], "p-sin valor.xlsx": ["004"]}
    assert note == "5 filas repartidas en 3 archivos."


def test_una_celda_combinada_vale_para_todas_sus_filas(tmp_path, make_ctx):  # noqa: F811
    rows = [["Zona", "Tienda"], ["Norte", "a"], [None, "b"], ["Sur", "c"], [None, "d"], [None, "e"]]
    path = _book(tmp_path / "z.xlsx", ("Hoja1", rows), prepare=lambda b: [b.active.merge_cells(r) for r in ("A2:A3", "A4:A6")])
    files, _ = _split(make_ctx, path, modo="columna", columna="Zona")
    assert {n: [r[1] for r in _values(f)[1:]] for n, f in files.items()} == {"z-Norte.xlsx": ["a", "b"], "z-Sur.xlsx": ["c", "d", "e"]}
    assert [str(m) for m in _sheet(files["z-Sur.xlsx"]).merged_cells.ranges] == ["A2:A4"]


def test_la_tabla_encoge_y_su_fila_de_totales_no_va(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        table = Table(displayName="Ventas", ref="A3:C9", totalsRowCount=1)
        table._initialise_columns()
        for column, title in zip(table.tableColumns, SALES[0], strict=True):
            column.name = title
        table.autoFilter.ref = "A3:C8"
        book.active.add_table(table)

    rows = [["Informe de ventas"], [], *SALES, ["Total", None, "=SUBTOTAL(109,Ventas[Importe])"]]
    files, _ = _split(make_ctx, _book(tmp_path / "t.xlsx", ("Hoja1", rows), prepare=prepare), modo="columna", columna="provincia")
    ws = _sheet(files["t-Lugo.xlsx"])
    table = ws.tables["Ventas"]
    assert (table.ref, table.autoFilter.ref, table.totalsRowCount) == ("A3:C5", "A3:C5", None)
    assert [r[0] for r in _values(files["t-Lugo.xlsx"])] == ["Informe de ventas", None, "Pedido", "002", "005"]
    assert "Total" not in {r[0] for f in files.values() for r in _values(f)}


@pytest.mark.parametrize("said", ["filtro", "imprimir", "inmovilizar", "nada"])
def test_el_libro_dice_donde_estan_los_titulos(tmp_path, make_ctx, said):  # noqa: F811
    """«Listado | 2026» tiene dos datos y parece una fila de la tabla; el filtro, la impresión o las filas fijas dicen que no."""
    def prepare(book):
        ws = book.active
        if said == "filtro":
            ws.auto_filter.ref = "A3:C8"
        elif said == "imprimir":
            ws.print_title_rows = "1:3"
        elif said == "inmovilizar":
            ws.freeze_panes = "B4"

    path = _book(tmp_path / "l.xlsx", ("Hoja1", [["Listado", 2026], [None, "Zona norte", "sin IVA"], *SALES]), prepare=prepare)
    files, _ = _split(make_ctx, path, modo="partes", partes=2)
    first, second = (_values(f) for f in files.values())
    if said == "nada":
        assert second[1][0] != "Pedido"
        return
    assert first[:3] == second[:3] == [["Listado", 2026, None], [None, "Zona norte", "sin IVA"], SALES[0]] and [len(first), len(second)] == [6, 5]
    ws = _sheet(files["l-2.xlsx"])
    assert {"filtro": ws.auto_filter.ref == "A3:C5", "imprimir": ws.print_title_rows == "$1:$3", "inmovilizar": ws.freeze_panes == "B4"}[said]


def test_un_titulo_combinado_con_la_fila_de_encima(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        book.active.merge_cells("A1:A2")
        book.active.merge_cells("B1:C1")
        book.active.freeze_panes = "A3"

    path = _book(tmp_path / "m.xlsx", ("Hoja1", [["Zona", "Ventas", None], [None, "ene", "feb"], ["Sur", 1, 2], ["Norte", 3, 4]]), prepare=prepare)
    assert list(_split(make_ctx, path, modo="columna", columna="zona")[0]) == ["m-Sur.xlsx", "m-Norte.xlsx"]


def test_las_reglas_siguen_a_sus_celdas(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        ws = book.active
        ws["E1"] = 25
        for where, rule in (("C2:C6", CellIsRule(operator="greaterThan", formula=["$E$1"], fill=RED)), ("A2:A6", FormulaRule(formula=["$C2>10"], fill=RED)),
                            ("B2:B6", CellIsRule(operator="equal", formula=["$B$4"], fill=RED)), ("C6", FormulaRule(formula=["C2>1"], fill=RED))):
            ws.conditional_formatting.add(where, rule)
        for kind, text, cells in (("whole", "0", "C2:C6"), ("list", "$B$2:$B$3", "B2:B6")):
            check = DataValidation(type=kind, operator="greaterThan" if kind == "whole" else None, formula1=text)
            check.add(cells)
            ws.add_data_validation(check)

    files, note = _split(make_ctx, _book(tmp_path / "r.xlsx", ("Hoja1", SALES), prepare=prepare), modo="filas", filas=3)
    ws = _sheet(files["r-2.xlsx"])
    # Las filas 5 y 6 son ahora la 2 y la 3. La que compara con una celda que está en otro archivo no va, y la que mira cuatro filas más arriba, tampoco.
    assert {str(r.sqref): r.rules[0].formula for r in ws.conditional_formatting} == {"C2:C3": ["$E$1"], "A2:A3": ["$C2>10"]}
    assert [(str(d.sqref), d.type) for d in ws.data_validations.dataValidation] == [("C2:C3", "whole")]
    assert note.endswith("1 lista(s) desplegable(s) que salían de otras celdas no se han incluido.")


def test_formulas_enlaces_y_dibujos_al_repartir(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        ws = book.active
        ws["A3"].hyperlink = "https://example.com/dos"
        ws["A2"].hyperlink = "https://example.com/uno"
        ws["B2"].comment = Comment("ojo", "Ana")

    path = _book(tmp_path / "f.xlsx", ("Hoja1", [["Web", "n", "doble"], ["uno", 1, "=B2*2"], ["dos", 2, "=B3*2"]]), ("Otra", [["x"]]), prepare=prepare)
    files, note = _split(make_ctx, _solved(path, 1, C2=2), modo="filas", filas=1)
    ws = _sheet(files["f-2.xlsx"])
    assert (ws["A2"].value, ws["A2"].hyperlink.target, ws["C2"].value) == ("dos", "https://example.com/dos", None)
    assert _values(files["f-1.xlsx"])[1] == ["uno", 1, 2] and "example.com/dos" not in _inside(files["f-1.xlsx"])
    assert "ojo" not in _inside(files["f-1.xlsx"])
    assert note == ("2 filas repartidas en 2 archivos. Se ha dividido la hoja «Hoja1», que era la que estaba abierta. Las fórmulas llevan su resultado. "
                    "Las imágenes, los gráficos y los comentarios de la hoja no se han incluido. "
                    "1 fórmula(s) sin su resultado guardado salen vacías: abre el libro en Excel, guárdalo y vuelve a dividirlo.")


def test_las_filas_que_ocultaba_un_filtro_se_ven(tmp_path, make_ctx):  # noqa: F811
    def prepare(book):
        ws = book.active
        ws.auto_filter.ref = "A1:C6"
        ws.auto_filter.add_filter_column(1, ["Lugo"])
        for n in (2, 4, 5):
            ws.row_dimensions[n].hidden = True

    files, note = _split(make_ctx, _book(tmp_path / "h.xlsx", ("Hoja1", SALES), prepare=prepare), modo="partes", partes=2)
    assert "están también las filas que ocultaba" in note
    for f in files.values():
        ws = _sheet(f)
        assert not any(d.hidden for d in ws.row_dimensions.values()) and not ws.auto_filter.filterColumn


def test_se_divide_la_hoja_que_estaba_abierta(tmp_path, make_ctx):  # noqa: F811
    path = _book(tmp_path / "a.xlsx", ("Notas", [["nada"], ["x"]]), ("Pedidos", SALES), prepare=lambda b: setattr(b, "active", 1))
    files, note = _split(make_ctx, path, modo="partes", partes=2)
    assert _sheet(files["a-1.xlsx"]).title == "Pedidos" and "«Pedidos»" in note and "nada" not in _inside(files["a-1.xlsx"])


def test_no_se_declara_una_parte_que_no_esta(tmp_path, make_ctx):  # noqa: F811
    path = _patched(_book(tmp_path / "a.xlsx", ("Hoja1", SALES)), "[Content_Types].xml", lambda s: s.replace(
        "</Types>", '<Override PartName="/xl/nada.xml" ContentType="application/xml"/></Types>'))
    files, _ = _split(make_ctx, path, modo="partes", partes=2)
    assert "nada.xml" not in _inside(files["a-1.xlsx"])


def test_lo_que_no_se_puede_dice_por_que(tmp_path, make_ctx):  # noqa: F811
    path = _book(tmp_path / "a.xlsx", ("Hoja1", SALES))
    broken = _patched(_book(tmp_path / "rota.xlsx", ("Hoja1", SALES)), "xl/worksheets/sheet1.xml", lambda s: s.replace('r="B3"', 'r="BB"'))
    for book, options, code, detail in ((path, {"modo": "columna", "columna": "País"}, ErrorCode.INVALID_OPTIONS, "split_column:País>Pedido, Provincia, Importe"),
                                        (path, {"modo": "columna"}, ErrorCode.INVALID_OPTIONS, "split_column_missing"),
                                        (broken, {"modo": "partes"}, ErrorCode.CORRUPT_FILE, "file_damaged:rota.xlsx")):
        with pytest.raises(ToolError) as err:
            _split(make_ctx, book, **options)
        assert (err.value.code, err.value.detail) == (code, detail)


@needs_lo
def test_xls_y_ods_tambien(tmp_path, make_ctx):  # noqa: F811
    path = _book(tmp_path / "v.xlsx", ("Hoja1", SALES), ("Otra", [["z", 1]]))
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to", "ods", "--outdir", str(tmp_path), str(path)],
                   check=True, capture_output=True, timeout=90)
    subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp_path}/perfil", "--headless", "--convert-to", "xls", "--outdir", str(tmp_path), str(path)],
                   check=True, capture_output=True, timeout=90)
    for ext in ("ods", "xls"):
        files, _ = _split(make_ctx, tmp_path / f"v.{ext}")
        assert list(files) == ["v-Hoja1.xlsx", "v-Otra.xlsx"] and [r[0] for r in _values(files["v-Hoja1.xlsx"])] == [r[0] for r in SALES]
        files, _ = _split(make_ctx, tmp_path / f"v.{ext}", modo="columna", columna="Provincia")
        assert list(files) == ["v-Cádiz.xlsx", "v-Lugo.xlsx", "v-sin valor.xlsx"]
