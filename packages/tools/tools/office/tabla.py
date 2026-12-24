"""Un CSV como tabla para imprimir (csv-a-pdf, y los CSV de convertir-a-pdf y de los correos).

Un CSV no trae formato. Se le da el de un listado corriente: el encabezado en negrita y repetido en cada página, una línea
fina entre filas, los números a la derecha y los textos largos en varias líneas (antes se cortaban en el borde de su
columna). Las celdas van siempre como texto, tal cual están en el archivo: ni fórmulas, ni ceros de menos (D-277).
"""
from __future__ import annotations

import re
from pathlib import Path

from core.errors import ErrorCode, ToolError

A4 = 9
SAMPLE = 500  # filas que se miran para decidir el ancho y la alineación
MIN_WIDTH, MAX_WIDTH = 6, 45  # en caracteres
MAX_REPEATED_WIDTH = 30
SYMBOLS = re.compile(r"^(?:[€$£]\s?)?([-+]?[\d.,]*\d)(?:\s?(?:[€$£%]|EUR|USD))?$")


def _is_number(text: str) -> bool:
    from tools.utils.datos import to_number

    m = SYMBOLS.match(text.strip())
    return m is not None and any(to_number(m[1], decimal) is not None for decimal in ("coma", "punto"))


def _has_header(rows: list[list[str]], start: int) -> bool:
    """La primera fila es de títulos si todo son textos distintos: un importe, una fecha o un correo ya son datos."""
    cells = [c.strip() for c in rows[start] if c.strip()]
    return (len(rows) > start + 1 and len(cells) > 1 and len(set(cells)) == len(cells)
            and not any(_is_number(c) or "@" in c or re.match(r"\d{1,4}[-/.]\d{1,2}[-/.]\d", c) for c in cells))


def printable_table(rows: list[list[str]], dst: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from tools.utils.datos import EXCEL_COLS, EXCEL_ROWS, MAX_CELL_CHARS, table_start

    width = max((len(r) for r in rows), default=0)
    if len(rows) > EXCEL_ROWS:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"excel_rows:{len(rows)}>{EXCEL_ROWS}")
    if width > EXCEL_COLS:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"excel_cols:{width}>{EXCEL_COLS}")
    start = table_start(rows)
    header = bool(rows) and _has_header(rows, start)
    body = [r for r in rows[start + header: start + SAMPLE] if any(c.strip() for c in r)]

    wb = Workbook(write_only=True)
    ws = wb.create_sheet()
    numeric, widths = [], []
    for i in range(width):
        values = [r[i].strip() for r in body if i < len(r) and r[i].strip()]
        numeric.append(bool(values) and sum(map(_is_number, values)) >= 0.8 * len(values))
        title = len(rows[start][i]) if header and i < len(rows[start]) else 0
        longest = max([title, *(len(line) for v in values for line in v.splitlines())])
        widths.append(min(MAX_WIDTH, max(MIN_WIDTH, longest)) + 2 + numeric[i])  # con su hueco: si no, un importe se pega al texto de al lado
        ws.column_dimensions[get_column_letter(i + 1)].width = widths[-1]
    ws.page_setup.paperSize = A4  # el ajuste al ancho lo pone después `prepare_xlsx`, como a cualquier libro
    ws.page_margins.left = ws.page_margins.right = 0.5
    ws.page_margins.top = ws.page_margins.bottom = 0.6
    if header:
        ws.print_title_rows = f"{start + 1}:{start + 1}"
        if widths[0] <= MAX_REPEATED_WIDTH:
            ws.print_title_cols = "A:A"

    def style(bold: bool, right: bool):
        cell = WriteOnlyCell(ws)
        cell.alignment = Alignment(horizontal="right" if right else None, indent=int(right), vertical="top", wrap_text=not right or bold)
        cell.border = Border(bottom=Side("thin", "808080") if bold else Side("hair", "BFBFBF"))
        if bold:
            cell.font, cell.fill = Font(name="Calibri", size=11, bold=True), PatternFill("solid", fgColor="F2F2F2")
        return cell._style  # la misma para todas: ponerla celda a celda multiplica el tiempo

    head, plain = [style(True, right) for right in numeric], [style(False, right) for right in numeric]
    for r, row in enumerate(rows):
        styles = None if r < start else head if header and r == start else plain
        cells = []
        for i in range(width if styles else len(row)):
            text = ILLEGAL_CHARACTERS_RE.sub("", row[i])[:MAX_CELL_CHARS] if i < len(row) else ""
            cell = WriteOnlyCell(ws, value=text or None)
            if text:
                cell.data_type = "s"  # aunque empiece por «=», «+», «-» o «@»
            if styles:
                cell._style = styles[i]
            cells.append(cell)
        ws.append(cells)
    wb.save(dst)
    return dst
