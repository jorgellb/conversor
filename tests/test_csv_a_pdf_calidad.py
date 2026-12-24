"""Un CSV en PDF es un listado que se lee: encabezado en cada página, números a la derecha y textos largos enteros."""
from __future__ import annotations

import csv
import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook
from contexto import make_ctx  # noqa: F401  (fixture)

from tools.office.office_a_pdf import prepared, readable

LONG = "Transferencia por el alquiler del local de la calle Mayor, mes de enero, según el contrato firmado en diciembre"
BANK = [["Extracto de la cuenta ES12 3456 7890 del 01/01/2026 al 31/03/2026, titular Lucía Peña Íñiguez y otros"], [],
        ["Fecha", "Concepto", "Importe", "Código"], ["05/12/2026", LONG, "-1.250,00 €", "00123"], ["06/12/2026", "Recibo luz", "48,20 €", "00456"]]


def _table(make_ctx, tmp_path: Path, rows: list[list[str]], delimiter: str = ";") -> Path:  # noqa: F811
    src = tmp_path / "datos.csv"
    with src.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter=delimiter).writerows(rows)
    ctx = make_ctx("csv-a-pdf", [src])
    ctx.work.mkdir(parents=True, exist_ok=True)
    return prepared(ctx, *readable(ctx, src, "csv"))[0]


def test_header_numbers_and_long_texts(make_ctx, tmp_path):  # noqa: F811
    ws = load_workbook(_table(make_ctx, tmp_path, BANK)).active
    assert ws.print_titles == "'Sheet'!$3:$3,'Sheet'!$A:$A" and ws.page_setup.paperSize == 9
    assert ws["A3"].font.bold and ws["A3"].font.name == "Calibri" and not ws["A1"].font.bold and not ws["A4"].font.bold
    assert ws["C4"].alignment.horizontal == ws["C3"].alignment.horizontal == "right"
    assert ws["D4"].alignment.horizontal != "right"  # «00123» es un código
    assert ws["B4"].alignment.wrap_text and ws["B4"].value == LONG
    assert ws.column_dimensions["A"].width < 20  # el título no ensancha la primera columna


def test_cells_stay_as_text(make_ctx, tmp_path):  # noqa: F811
    ws = load_workbook(_table(make_ctx, tmp_path, [["nombre", "valor"], ["=1+1", "01,50"], ["+34600", "3"], ["a\x01b", "4"]])).active
    assert [ws[c].value for c in ("A2", "B2", "A3", "B3", "A4")] == ["=1+1", "01,50", "+34600", "3", "ab"]
    assert ws["A2"].data_type == "s"


@pytest.mark.parametrize("rows", [
    [["28001", "Madrid", "12.5"], ["01001", "Vitoria", "3.75"]], [["Ana", "ana@ejemplo.es"], ["Luis", "luis@ejemplo.es"]],
    [["05/12/2026", "Recibo"], ["06/12/2026", "Compra"]], [["solo"], ["una"], ["columna"]], [["a", "b"]], [],
])
def test_a_first_row_of_data_is_not_a_header(make_ctx, tmp_path, rows):  # noqa: F811
    ws = load_workbook(_table(make_ctx, tmp_path, rows, ",")).active
    assert not ws.print_titles and not ws["A1"].font.bold


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice no instalado")
def test_the_header_is_drawn_on_every_page(make_ctx, tmp_path):  # noqa: F811
    import pypdfium2 as pdfium

    from tools.office.hojas import libreoffice

    book = _table(make_ctx, tmp_path, [*BANK, *([BANK[3]] * 60)])
    ctx = make_ctx("csv-a-pdf", [tmp_path / "datos.csv"])
    ctx.work.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(libreoffice(ctx, book, "pdf"))
    texts = [" ".join(page.get_textpage().get_text_range().split()) for page in doc]
    assert len(doc) > 1 and [round(v) for v in doc[0].get_size()] == [595, 842]
    assert all("Fecha Concepto Importe" in t and LONG in t for t in texts)
