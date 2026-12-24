"""Un libro de Excel normal sale en el PDF como en Excel: con los números en español y sin columnas en hojas sueltas."""
from __future__ import annotations

import datetime as dt
import io
import re
import shutil
import zipfile
from pathlib import Path

import pytest
import respx
from httpx import Response
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.worksheet.pagebreak import Break
from openpyxl.worksheet.table import Table
from contexto import make_ctx, run  # noqa: F401  (fixture)
from test_tools import _gotenberg

from tools.office.preparar import localized, prepare_charts, prepare_rtf, prepare_xlsx

needs_soffice = pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice no instalado")


def _book(path: Path, columns: int = 8, width: float = 18, rows: int = 5) -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Ventas"
    for r in range(1, rows + 1):
        ws.append([f"dato {r},{c}" for c in range(1, columns + 1)])
    for c in range(columns):
        ws.column_dimensions[ws.cell(1, c + 1).column_letter].width = width
    wb.save(path)
    return wb


def _sent(route) -> zipfile.ZipFile:
    """El libro que se le manda a Gotenberg."""
    body = route.calls.last.request.content
    return zipfile.ZipFile(io.BytesIO(body[body.index(b"PK\x03\x04"):body.rindex(b"PK\x05\x06") + 22]))


@pytest.fixture
def convert(make_ctx, fixtures_dir):  # noqa: F811
    def go(src: Path, options: dict | None = None, tool: str = "excel-a-pdf", locale: str = "es") -> zipfile.ZipFile:
        with respx.mock:
            route = respx.post(_gotenberg("/forms/libreoffice/convert")).mock(
                return_value=Response(200, content=(fixtures_dir / "texto.pdf").read_bytes()))
            ctx = make_ctx(tool, [src], options)
            ctx.locale = locale
            run(tool, ctx)
            return _sent(route)

    return go


def _sheet(book: zipfile.ZipFile) -> dict:
    ws = load_workbook(io.BytesIO(book.fp.getvalue())).active
    fit = ws.sheet_properties.pageSetUpPr
    return {"fit": bool(fit and fit.fitToPage), "width": ws.page_setup.fitToWidth, "height": ws.page_setup.fitToHeight,
            "orientation": ws.page_setup.orientation, "scale": ws.page_setup.scale}


def _formats(book: zipfile.ZipFile) -> dict[str, str]:
    ws = load_workbook(io.BytesIO(book.fp.getvalue())).active
    return {cell.coordinate: cell.number_format for row in ws for cell in row}


def test_numbers_and_dates_use_the_spanish_format(convert, tmp_path):
    src = tmp_path / "importes.xlsx"
    wb = Workbook()
    ws = wb.active
    for row, (value, fmt) in enumerate(((2147.45, '#,##0.00 "€"'), (dt.date(2026, 12, 5), "mm-dd-yy"), (1234.5, "General"), (0.21, "0.0%"),
                                        (dt.date(2026, 12, 5), "[$-F800]dddd, mmmm dd, yyyy"), ("0012", "@"), (dt.date(2026, 12, 5), "[$-409]mmmm d"),
                                        (3.5, '[Red]0.00;[$-40A]0.00')), 1):
        ws.cell(row, 1, value).number_format = fmt
    wb.save(src)
    got = _formats(convert(src))
    assert got["A1"] == '[$-C0A]#,##0.00 "€"'
    assert got["A2"] == "[$-C0A]dd/mm/yyyy"  # la fecha corta de Excel, que depende del país del ordenador
    assert got["A3"] == "[$-C0A]General" and got["A4"] == "[$-C0A]0.0%"
    assert got["A5"] == '[$-C0A]dddd, d "de" mmmm "de" yyyy'
    assert got["A6"] == "@" and got["A7"] == "[$-409]mmmm d"  # el texto y lo que ya dice su país, como estaban
    assert got["A8"] == "[Red]0.00;[$-C0A]0.00"
    # En la web en inglés, los formatos del libro se quedan como los pinta LibreOffice.
    assert _formats(convert(src, locale="en"))["A1"] == '#,##0.00 "€"'


def test_the_country_of_the_book_wins():
    assert localized("0.00", "80A") == "[$-80A]0.00"
    from tools.office.preparar import localize_styles

    xml = ('<styleSheet xmlns="x"><numFmts count="2"><numFmt numFmtId="164" formatCode="[$$-80A]#,##0.00"/>'
           '<numFmt numFmtId="165" formatCode="0.0"/></numFmts><cellXfs count="1"><xf numFmtId="4"/></cellXfs></styleSheet>')
    out = localize_styles(xml)
    assert 'formatCode="[$-80A]0.0"' in out and 'formatCode="[$-80A][$$-80A]#,##0.00"' in out  # México: 1,234.50
    assert 'count="3"' in out and re.search(r'numFmtId="(\d+)" formatCode="\[\$-80A\]#,##0.00"/>', out)


def test_wide_table_fits_and_turns_the_page(convert, tmp_path):
    src = tmp_path / "ventas.xlsx"
    _book(src)
    assert _sheet(convert(src)) == {"fit": True, "width": 1, "height": 0, "orientation": "landscape", "scale": None}
    _book(src, columns=6, width=16)  # un poco más ancha que el papel: se reduce sin girar
    assert _sheet(convert(src))["orientation"] == "portrait"
    _book(src, columns=20, width=12)  # con 33 semanas o 20 columnas corrientes, la letra se quedaba en 4 puntos
    assert _sheet(convert(src))["width"] == 1
    _book(src, columns=33, width=9.14)
    assert _sheet(convert(src))["width"] == 2
    _book(src, columns=60, width=20)
    assert _sheet(convert(src))["width"] == 5


def test_the_books_own_page_setup_is_kept(convert, tmp_path):
    src = tmp_path / "ajustado.xlsx"
    own = {
        "escala": lambda ws: setattr(ws.page_setup, "scale", 80),
        "salto": lambda ws: ws.col_breaks.append(Break(id=4, man=True)),
        "ajuste": lambda ws: (setattr(ws.sheet_properties.pageSetUpPr, "fitToPage", True), setattr(ws.page_setup, "fitToHeight", 2)),
    }
    for name, change in own.items():
        wb = _book(src)
        change(wb.active)
        wb.save(src)
        got = _sheet(convert(src))
        assert got["orientation"] is None and got["fit"] == (name == "ajuste") and got["height"] != 0, name
    wb = _book(src)
    wb.active.print_area = "A1:C5"  # lo que se imprime cabe
    wb.save(src)
    assert _sheet(convert(src))["orientation"] == "portrait"


def _setup(book: zipfile.ZipFile) -> tuple:
    """(papel, filas y columnas que se repiten) de la primera hoja."""
    ws = load_workbook(io.BytesIO(book.fp.getvalue())).active
    return ws.page_setup.paperSize, ws.print_titles or None


def _titled(convert, src: Path, change, rows: int = 5, **kw) -> str | None:
    wb = _book(src, rows=rows)
    change(wb.active)
    wb.save(src)
    return _setup(convert(src, **kw))[1]


def test_frozen_rows_and_table_headers_are_on_every_page(convert, tmp_path):
    src = tmp_path / "listado.xlsx"

    def table(ref: str, **kw):
        return lambda ws: ws.add_table(Table(displayName=f"T{ref[1:].replace(':', '')}", ref=ref, **kw))

    def scrolled(ws):
        ws.freeze_panes = "A4"
        ws.sheet_view.topLeftCell = "A3"  # se inmovilizó con la hoja bajada: solo se ve la fila 3
        ws.sheet_view.pane.ySplit = 1

    cases = {
        "inmovilizada": (lambda ws: setattr(ws, "freeze_panes", "A2"), "'Ventas'!$1:$1"),
        "filas y columnas": (lambda ws: setattr(ws, "freeze_panes", "C4"), "'Ventas'!$1:$3,'Ventas'!$A:$B"),
        "muchas filas": (lambda ws: setattr(ws, "freeze_panes", "A13"), "'Ventas'!$12:$12"),
        "bajada": (scrolled, "'Ventas'!$3:$3"),
        "tabla": (table("A2:H20"), "'Ventas'!$2:$2,'Ventas'!$A:$A"),
        "filtro": (lambda ws: setattr(ws.auto_filter, "ref", "A1:H20"), "'Ventas'!$1:$1,'Ventas'!$A:$A"),
        "tabla pequeña arriba": (table("A1:H4"), None),
        "nada": (lambda ws: None, None),
    }
    for name, (change, expected) in cases.items():
        assert _titled(convert, src, change, rows=20) == expected, name

    def two(ws):
        table("A1:C9")(ws)
        table("A11:C20")(ws)

    assert _titled(convert, src, two, rows=20) is None


def test_the_books_own_titles_and_print_area_win(convert, tmp_path):
    src = tmp_path / "propio.xlsx"

    def own(ws):
        ws.freeze_panes = "A2"
        ws.print_title_rows = "3:4"

    def area(ws):
        ws.freeze_panes = "A2"
        ws.print_area = "A5:C9"  # la fila 1 se ha dejado fuera a propósito

    assert _titled(convert, src, own, rows=20) == "'Ventas'!$3:$4"
    assert _titled(convert, src, area, rows=20) is None
    wb = _book(src)
    wb.active.title = "Año '26 & más"
    wb.active.freeze_panes = "A2"
    wb.save(src)
    assert _setup(convert(src))[1] == "'Año ''26 & más'!$1:$1"


def test_a_sheet_without_paper_is_a4_in_spanish(convert, tmp_path):
    """LibreOffice toma carta, que es lo que dice la norma; Excel imprime en el papel de la impresora."""
    src = tmp_path / "ventas.xlsx"
    wb = _book(src, columns=2)
    assert _setup(convert(src))[0] == 9 and _setup(convert(src, {"ajustar_ancho": False}))[0] == 9
    assert _setup(convert(src, locale="en"))[0] is None
    wb.active.page_setup.paperSize = 8
    wb.save(src)
    assert _setup(convert(src))[0] == 8  # A3: el que dice el libro


def test_word_and_rtf_without_paper_are_a4_in_spanish(tmp_path):
    from docx import Document

    src, out = tmp_path / "a.docx", tmp_path / "b.docx"
    doc = Document()
    doc.add_paragraph("Hola")
    doc.save(src)
    assert prepare_charts(src, out, "es") == src or Document(out).sections[0].page_width == doc.sections[0].page_width  # ya lo dice
    size = doc.sections[0]._sectPr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pgSz")
    size.getparent().remove(size)
    doc.save(src)
    assert round(Document(prepare_charts(src, out, "es")).sections[0].page_width.mm) == 210
    assert prepare_charts(src, out, "en") == src
    rtf = tmp_path / "a.rtf"
    rtf.write_bytes(rb"{\rtf1\ansi Hola\par}")
    assert prepare_rtf(rtf, tmp_path / "b.rtf", "es").read_bytes() == rb"{\rtf1\paperw11906\paperh16838\ansi Hola\par}"
    assert prepare_rtf(rtf, tmp_path / "b.rtf", "en") == rtf
    rtf.write_bytes(rb"{\rtf1\ansi\paperw12240\paperh15840 Hola\par}")
    assert prepare_rtf(rtf, tmp_path / "b.rtf", "es") == rtf


def test_options_that_turn_it_off(convert, tmp_path):
    src = tmp_path / "ventas.xlsx"
    _book(src)
    assert not _sheet(convert(src, {"ajustar_ancho": False}))["fit"]
    single = convert(src, {"hoja_una_pagina": True})
    assert not _sheet(single)["fit"] and _setup(single) == (None, None)  # del tamaño que haga falta, sin papel ni títulos
    csv = tmp_path / "clientes.csv"
    csv.write_text("\n".join(";".join(f"columna larga {c}" for c in range(12)) for _ in range(3)), encoding="utf-8")
    assert _sheet(convert(csv, tool="csv-a-pdf"))["fit"] and not _sheet(convert(csv, {"ajustar_ancho": False}, "csv-a-pdf"))["fit"]


def test_cells_and_extras_are_untouched(convert, tmp_path):
    src = tmp_path / "completo.xlsx"
    wb = _book(src, columns=3)
    ws = wb.active
    ws.sheet_properties.tabColor = "FF0000"
    ws["A1"] = "Peñíscola & <Íñigo>"
    ws["B2"] = "=SUM(1,2)"
    ws["C3"] = 1500.5
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=3, min_row=1, max_row=5), titles_from_data=True)
    chart.y_axis.number_format = '#,##0.00 "€"'
    ws.add_chart(chart, "N2")  # el gráfico es lo que más sobresale
    wb.save(src)
    book = convert(src)
    after = load_workbook(io.BytesIO(book.fp.getvalue())).active
    assert (after["A1"].value, after["B2"].value, after["C3"].value) == ("Peñíscola & <Íñigo>", "=SUM(1,2)", 1500.5)
    assert after.sheet_properties.tabColor.rgb == "00FF0000" and after.sheet_properties.pageSetUpPr.fitToPage
    assert after.page_setup.orientation == "landscape" and len(after._charts) == 1
    assert "[$-C0A]#,##0.00" in book.read("xl/charts/chart1.xml").decode()
    with zipfile.ZipFile(src) as original:
        cells = re.search(rb"<sheetData>.*</sheetData>", original.read("xl/worksheets/sheet1.xml"), re.S).group(0)
    assert cells in book.read("xl/worksheets/sheet1.xml")


def test_a_strange_book_is_converted_as_before(tmp_path):
    src = tmp_path / "raro.xlsx"
    with zipfile.ZipFile(src, "w") as zf:
        zf.writestr("xl/styles.xml", b"\xff\xfe\x00")
    assert prepare_xlsx(src, tmp_path / "no.xlsx", "es", True) == src


@needs_soffice
def test_old_xls_goes_through_xlsx(convert, make_ctx, tmp_path):  # noqa: F811
    from tools.office.hojas import libreoffice

    src = tmp_path / "antiguo.xlsx"
    wb = _book(src)
    wb.active["A1"] = 1234.5
    wb.active["A1"].number_format = '#,##0.00 "€"'
    wb.save(src)
    ctx = make_ctx("excel-a-pdf", [src])
    ctx.work.mkdir(parents=True, exist_ok=True)
    xls = shutil.copyfile(libreoffice(ctx, src, "xls:MS Excel 97"), tmp_path / "antiguo.xls")
    book = convert(xls)
    assert _formats(book)["A1"].startswith("[$-C0A]") and _sheet(book)["fit"]


@needs_soffice
def test_columns_are_not_left_alone_on_another_page(make_ctx, tmp_path):  # noqa: F811
    """Con LibreOffice de verdad: los importes, en español, y la última columna, en la misma hoja que la primera."""
    import pypdfium2 as pdfium

    from tools.office.hojas import libreoffice

    src = tmp_path / "ventas.xlsx"
    wb = _book(src)
    wb.active["H1"] = 2147.45
    wb.active["H1"].number_format = '#,##0.00 "€"'
    wb.save(src)
    ctx = make_ctx("excel-a-pdf", [src])
    ctx.work.mkdir(parents=True, exist_ok=True)
    ready = prepare_xlsx(src, ctx.work / "listo.xlsx", "es", True)
    doc = pdfium.PdfDocument(libreoffice(ctx, ready, "pdf"))
    text = doc[0].get_textpage().get_text_range()
    assert len(doc) == 1 and "dato 1,1" in text and "2.147,45 €" in text


@needs_soffice
def test_titles_are_drawn_on_every_page(make_ctx, tmp_path):  # noqa: F811
    """Con LibreOffice de verdad: 33 columnas y 60 filas, en cuatro páginas A4 que dicen todas qué es cada fila y cada columna."""
    import pypdfium2 as pdfium

    from tools.office.hojas import libreoffice

    src = tmp_path / "tiendas.xlsx"
    wb = Workbook()
    wb.active.append(["Tienda", *(f"Semana {n}" for n in range(1, 32)), "Total"])
    for n in range(60):
        wb.active.append([f"Local {n}", *([1500] * 32)])
    wb.active.freeze_panes = "B2"
    wb.save(src)
    ctx = make_ctx("excel-a-pdf", [src])
    ctx.work.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(libreoffice(ctx, prepare_xlsx(src, ctx.work / "listo.xlsx", "es", True), "pdf"))
    texts = [page.get_textpage().get_text_range() for page in doc]
    assert len(doc) == 4 and [round(v) for v in doc[0].get_size()] == [842, 595]
    assert all("Tienda" in t and "Local" in t and "Semana" in t for t in texts)
    assert sum("Total" in t for t in texts) == 2
