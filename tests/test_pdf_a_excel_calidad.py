"""Las tablas de un PDF en Excel: importes que se pueden sumar y se ven igual, y celdas combinadas de verdad."""
from __future__ import annotations

import pytest

from tools.numeros import parse_amount


@pytest.mark.parametrize(("text", "locale", "value", "code"), [
    ("189,90 €", "es", 189.9, '#,##0.00\\ "€"'), ("11,2 %", "es", 0.112, "0.0\\ %"), ("21%", "es", 0.21, "0%"),
    ("(8.120,00)", "es", -8120, "#,##0.00;(#,##0.00)"), ("85,00-", "es", -85, "0.00"), ("−3.450,75", "es", -3450.75, "#,##0.00"),
    ("-85,00 €", "es", -85, '#,##0.00\\ "€"'), ("1.230", "es", 1230, "#,##0"), ("2026", "es", 2026, "General"), ("3,50", "es", 3.5, "0.00"),
    ("$1,234.56", "en", 1234.56, '"$"#,##0.00'), ("1 250,00 EUR", "es", 1250, '#,##0.00\\ "EUR"'),
])
def test_amounts_are_numbers_that_look_the_same(text, locale, value, code):
    assert parse_amount(text, locale) == (value, code)


@pytest.mark.parametrize("text", ["08001", "n. d.", "2-3", "15/12/2026", "8:30", "12,5 kg", "(12", "1.2.3", "€", "4300-", "ES91 2100 0418", ""])
def test_codes_dates_and_words_stay_as_text(text):
    assert parse_amount(text, "es") is None


def test_merged_cells_are_not_repeated(tmp_path):
    pytest.importorskip("docling_core")
    from docling_core.types.doc import DoclingDocument, TableCell, TableData
    from openpyxl import load_workbook

    from tools.convert.oficina import NOTES, workbook_from_document

    def cell(r, c, text, cols=1, rows=1, head=False):
        return TableCell(text=text, start_row_offset_idx=r, end_row_offset_idx=r + rows, start_col_offset_idx=c, end_col_offset_idx=c + cols,
                         row_span=rows, col_span=cols, column_header=head)

    doc = DoclingDocument(name="horario")
    doc.add_table(TableData(num_rows=4, num_cols=3, table_cells=[
        cell(0, 0, "Horario del curso 2026-2027, primer trimestre", cols=3, head=True), cell(1, 0, "Hora", head=True), cell(1, 1, "2026", head=True),
        cell(1, 2, "Importe", head=True), cell(2, 0, "10:20"), cell(2, 1, "Recreo", cols=2), cell(3, 0, "Total"), cell(3, 1, "1"), cell(3, 2, "1.189,90 €")]))
    workbook_from_document(doc, tmp_path / "h.xlsx", [1], False, True, "es", NOTES["es"])
    ws = load_workbook(tmp_path / "h.xlsx").active
    values = [[c.value for c in row] for row in ws]
    assert values == [["Horario del curso 2026-2027, primer trimestre", None, None], ["Hora", "2026", "Importe"], ["10:20", "Recreo", None],
                      ["Total", 1, 1189.9]]  # antes, «Horario del curso…Hora» y «Recreo» en cada celda
    assert {str(r) for r in ws.merged_cells.ranges} == {"A1:C1", "B3:C3"}
    assert ws["A1"].font.bold and ws["C2"].font.bold and not ws["C4"].font.bold
    assert ws["C4"].number_format == '#,##0.00\\ "€"' and ws.column_dimensions["A"].width < 20  # el título combinado no ensancha la primera


@pytest.mark.parametrize("together", [False, True])
def test_the_totals_below_the_table_are_kept(tmp_path, together):
    """Docling deja fuera de la tabla la base imponible, el IVA y el total de una factura: se perdían."""
    pytest.importorskip("docling_core")
    from docling_core.types.doc import BoundingBox, DocItemLabel, DoclingDocument, ProvenanceItem, Size, TableCell, TableData
    from openpyxl import load_workbook

    from tools.convert.oficina import NOTES, workbook_from_document

    def box(l, t, r):
        return BoundingBox(l=l, t=t, r=r, b=t + 10)

    def cell(r, c, text, l, right):
        return TableCell(text=text, start_row_offset_idx=r, end_row_offset_idx=r + 1, start_col_offset_idx=c, end_col_offset_idx=c + 1,
                         column_header=r == 0, bbox=box(l, 100 + 20 * r, right))

    doc = DoclingDocument(name="factura")
    doc.add_page(page_no=1, size=Size(width=595, height=842))
    doc.add_table(TableData(num_rows=2, num_cols=3, table_cells=[
        cell(0, 0, "Descripción", 54, 110), cell(0, 1, "Cant.", 370, 395), cell(0, 2, "Importe", 507, 541),
        cell(1, 0, "Mesa", 54, 80), cell(1, 1, "2", 370, 376), cell(1, 2, "898,00 €", 507, 541)]),
        prov=ProvenanceItem(page_no=1, bbox=BoundingBox(l=46, t=95, r=548, b=135), charspan=(0, 1)))

    def text(value, l, t, r):
        doc.add_text(DocItemLabel.TEXT, value, prov=ProvenanceItem(page_no=1, bbox=box(l, t, r), charspan=(0, 1)))

    for k, (label, amount) in enumerate([("Base imponible", "898,00 €"), ("IVA 21 %", "188,58 €"), ("TOTAL", "1.086,58 €")]):
        if together:
            text(f"{label} {amount}", 420, 140 + 18 * k, 541)
        else:
            text(label, 397, 140 + 18 * k, 461)
            text(amount, 497, 140 + 18 * k, 541)
    text("Forma de pago: transferencia a 30 días.", 52, 200, 413)
    workbook_from_document(doc, tmp_path / "f.xlsx", [1], False, True, "es", NOTES["es"])
    values = [[c.value for c in row] for row in load_workbook(tmp_path / "f.xlsx").active]
    assert values == [["Descripción", "Cant.", "Importe"], ["Mesa", 2, 898], [None, "Base imponible", 898], [None, "IVA 21 %", 188.58],
                      [None, "TOTAL", 1086.58]]


def test_a_table_that_goes_on_in_the_next_page_is_one_sheet(tmp_path):
    """Dos páginas de una misma tabla salían en dos hojas, con la fila del salto partida."""
    pytest.importorskip("docling_core")
    from docling_core.types.doc import BoundingBox, DocItemLabel, DoclingDocument, ProvenanceItem, Size, TableCell, TableData

    from tools.convert.docling_util import table_rows
    from tools.convert.estructura import join_tables

    def add(doc, page, top, rows):
        cells = [TableCell(text=text, start_row_offset_idx=r, end_row_offset_idx=r + 1, start_col_offset_idx=c, end_col_offset_idx=c + 1, column_header=r == 0)
                 for r, row in enumerate(rows) for c, text in enumerate(row)]
        doc.add_table(TableData(num_rows=len(rows), num_cols=3, table_cells=cells),
                      prov=ProvenanceItem(page_no=page, bbox=BoundingBox(l=50, t=top, r=540, b=top + 20 * len(rows)), charspan=(0, 1)))

    def document(second_header, between=""):
        doc = DoclingDocument(name="viajeros")
        for page in (1, 2):
            doc.add_page(page_no=page, size=Size(width=595, height=842))
        add(doc, 1, 700, [["Municipio", "Viajeros", "Var."], ["Ávila", "11.411", "1 %"], ["Madrigal de las", "2.929", "-3 %"]])
        if between:
            doc.add_text(DocItemLabel.TEXT, between)
        add(doc, 2, 70, [second_header, ["Altas Torres", "", ""], ["Cebreros", "8.798", "2 %"]])
        join_tables(doc)
        return doc

    doc = document(["Municipio", "Viajeros", "Var."])
    assert [table_rows(t, doc) for t in doc.tables] == [[["Municipio", "Viajeros", "Var."], ["Ávila", "11.411", "1 %"], ["Madrigal de las Altas Torres", "2.929", "-3 %"],
                                                        ["Cebreros", "8.798", "2 %"]]]
    assert len(document(["Provincia", "Hoteles", "Var."]).tables) == 2 and len(document(["Municipio", "Viajeros", "Var."], "Datos de 2026.").tables) == 2
