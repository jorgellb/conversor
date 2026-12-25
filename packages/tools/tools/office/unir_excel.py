"""unir-excel (D-477): varios libros en uno, con cada hoja en su pestaña tal como está, o con las filas de todos en una sola tabla.

Las hojas se llevan sin convertir (`libros_excel.py`): fórmulas, gráficos, tablas dinámicas y formatos condicionales siguen ahí. XLS,
ODS y CSV pasan antes a XLSX. La tabla, en cambio, es de valores: las columnas se casan por su título, estén en el orden que estén.
"""
from __future__ import annotations

import re
import zipfile
from itertools import islice
from pathlib import Path
from types import SimpleNamespace

from openpyxl.utils import column_index_from_string

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip
from tools.base import InputFile, ToolContext
from tools.office.antiguos import TARGETS, convert
from tools.office.libros_excel import CHUNK, Book, Books, S
from tools.office.vista import keep_view

# Lo que se lee entero en memoria: estilos, tablas y dibujos. Las hojas y sus textos van por trozos y no cuentan.
MAX_XML = 60 * 1024 * 1024
STREAMED = re.compile(r"/(?:worksheets/[^/]+|pivotCacheRecords[^/]*|sharedStrings[^/]*)\.xml$|/embeddings/")
EXCEL_ROWS = 1_048_576
EXCEL_COLS = 16_384
SAMPLE = 500  # filas de cada hoja que se miran para encontrar los títulos y dar ancho a las columnas
FILLED = re.compile(rb"""<(?:\w+:)?c(?=\s)[^>]*?\sr=["']([A-Z]{1,3})\d+["'](?:[^>]*[^>/])?>""")
UNSAVED = re.compile(rb"(?:</(?:\w+:)?f>|<(?:\w+:)?f\b[^>]*/>)\s*(?:<(?:\w+:)?v\s*/>|<(?:\w+:)?v></(?:\w+:)?v>)?\s*</(?:\w+:)?c>")

NOTES = {
    "es": {
        "rows": "{rows} filas de {sheets} hojas.",
        "partial": "No están en todas las hojas estas columnas, que en las demás quedan vacías: {names}.",
        "others": "De cada libro se ha usado la hoja que estaba abierta; quedan fuera {n}: {names}.",
        "above": "Lo que había encima de los títulos no se ha incluido en: {names}.",
        "formulas": "{n} fórmula(s) sin su resultado guardado salen vacías: abre el libro en Excel, guárdalo y vuelve a unirlos.",
        "origin": "Archivo", "sheet": "Hoja", "table": "Datos",
    },
    "en": {
        "rows": "{rows} rows from {sheets} sheets.",
        "partial": "These columns are not in every sheet and are left empty for the others: {names}.",
        "others": "The sheet that was open in each workbook was used; {n} left out: {names}.",
        "above": "What was above the headings has not been included for: {names}.",
        "formulas": "{n} formula(s) without a saved result come out empty: open the workbook in Excel, save it and merge again.",
        "origin": "File", "sheet": "Sheet", "table": "Data",
    },
}


def _readable(path: Path) -> bool:
    """Si es un XLSX de los normales: el «estricto» de ISO usa otras direcciones para todo y se pasa antes por LibreOffice."""
    try:
        with zipfile.ZipFile(path) as zf:
            types = zf.read("[Content_Types].xml")
            main = re.search(rb'PartName="/([^"]+)"[^>]*spreadsheetml\.sheet\.main\+xml', types)
            with zf.open(main[1].decode() if main else "xl/workbook.xml") as data:
                return S.encode() in data.read(1 << 16)
    except (KeyError, zipfile.BadZipFile, OSError):
        return False


def _from_csv(ctx: ToolContext, inp: InputFile, n: int, header: bool) -> Path:
    import openpyxl

    from tools.utils.datos import _fill_sheet, _safe_sheet_title, read_csv

    rows, _, sep = read_csv(ctx, inp.path)
    book = openpyxl.Workbook(write_only=True)
    _fill_sheet(book.create_sheet(_safe_sheet_title(Path(inp.name).stem, set())), rows,
                SimpleNamespace(encabezado=header, tipos=True, decimal="auto"), sep)
    path = ctx.work / f"csv-{n}.xlsx"
    book.save(path)
    return path


def _as_xlsx(ctx: ToolContext, inp: InputFile, n: int, header: bool) -> Path:
    ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
    if ext in ("csv", "txt"):
        return _from_csv(ctx, inp, n, header)
    if ext == "xlsx":
        check_zip(inp.path)
        if _readable(inp.path):
            return inp.path
    produced, _ = convert(ctx, inp, n, TARGETS["xls-a-xlsx"][1])
    if ext != "xls":  # de un XLS la vista la pasa el propio LibreOffice (D-475)
        keep_view(ctx.work / f"documento-{n}.{ext}", produced)
    return produced


# --- Una sola tabla ---------------------------------------------------------------------------------------------------


def _scan(path: Path, part: str) -> tuple[int, int]:
    """Las fórmulas que el programa que hizo el libro no calculó (openpyxl y pandas las escriben así) y la última columna con algo."""
    unsaved, columns, tail = 0, set(), b""
    with zipfile.ZipFile(path) as zf, zf.open(part) as data:
        while True:
            chunk = data.read(CHUNK)
            text = tail + chunk
            cut = text.rfind(b"</") if chunk else len(text)
            cut = max(0, text.rfind(b"<c", 0, cut)) if chunk and cut > 0 else cut
            unsaved += len(UNSAVED.findall(text, 0, cut))
            columns.update(FILLED.findall(text, 0, cut))
            tail = text[max(cut, 0):]
            if not chunk:
                return unsaved, max((column_index_from_string(c.decode()) for c in columns), default=0)


class Source:
    """Una hoja de la que se toman filas."""

    def __init__(self, sheet, book: str, width: int):
        self.sheet, self.book, self.width = sheet, book, width
        self.first = 0  # la primera fila de datos, contando desde cero
        self.columns: list[int] = []


def _table(ctx: ToolContext, paths: list[Path]) -> list[dict]:
    import openpyxl
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    from tools.utils.datos import Columns, cell_text, listed, table_start

    o, t = ctx.options, NOTES.get(ctx.locale, NOTES["es"])
    books, sources, left_out, above, unsaved = [], [], [], [], 0
    for path, inp in zip(paths, ctx.inputs, strict=True):
        try:
            book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        except (zipfile.BadZipFile, KeyError, ValueError, OSError, TypeError) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, "xlsx") from exc
        books.append(book)
        sheets = [ws for ws in book.worksheets if hasattr(ws, "iter_rows")]
        if o.hojas == "activa":
            chosen = [book.active] if book.active in sheets else sheets[:1]
            left_out += [f"{Path(inp.name).stem} › {ws.title}" for ws in sheets if ws not in chosen]
        else:
            chosen = sheets
        for ws in chosen:
            ws.reset_dimensions()  # hay programas que escriben una dimensión falsa (D-277)
            missing, width = _scan(path, ws._worksheet_path)
            sources.append(Source(ws, inp.name, width))
            unsaved += missing
    several = o.hojas == "todas" and len(sources) > len(paths)

    columns, widths, used = Columns(o.encabezado), [], []
    for source in sources:
        sample = [list(row) for row in islice(source.sheet.iter_rows(values_only=True), SAMPLE)]
        if not any(v is not None for row in sample for v in row):
            continue
        used.append(source)
        start = table_start(sample) if o.encabezado else -1
        header = (sample[start] if o.encabezado else [])[: source.width or None]
        source.columns = columns.add(header + [None] * (max(source.width, 0 if source.width else max(map(len, sample))) - len(header)))
        source.first = start + 1
        if any(v is not None for row in sample[:max(start, 0)] for v in row):
            above.append(Path(source.book).stem)
        widths += [0] * (len(columns.titles) - len(widths))
        for row in sample[max(start, 0):]:
            for place, value in zip(source.columns, row):
                if value is not None:
                    widths[place] = max(widths[place], min(60, len(cell_text(value))))
    if not used:
        raise ToolError(ErrorCode.CORRUPT_FILE, "Sin hojas")
    extra = ([t["origin"]] if o.origen else []) + ([t["sheet"]] if o.origen and several else [])
    if len(columns.titles) + len(extra) > EXCEL_COLS:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"excel_cols:{len(columns.titles) + len(extra)}>{EXCEL_COLS}")

    out = openpyxl.Workbook(write_only=True)
    ws = out.create_sheet(t["table"])
    for i, width in enumerate([*widths, *([max(len(Path(s.book).stem) for s in used)] if extra else []), *([14] if len(extra) > 1 else [])], 1):
        ws.column_dimensions[get_column_letter(i)].width = max(8, min(60, width) + 2)
    bold = Font(name="Calibri", size=11, bold=True)
    total = sum(max(0, s.sheet.max_row or 0) for s in used) or 1
    count = 0
    if o.encabezado:
        ws.freeze_panes = "A2"
        names = [*(cell_text(v) for v in columns.titles), *extra]
        cells = [WriteOnlyCell(ws, value=n or None) for n in names]
        for c in cells:
            c.font = bold
            if c.value:
                c.data_type = "s"
        ws.append(cells)
        count += 1
    for source in used:
        tags = [Path(source.book).stem, source.sheet.title][: len(extra)]
        for n, row in enumerate(source.sheet.iter_rows()):
            if n < source.first:
                continue
            values: list = [None] * len(columns.titles)
            for i, cell in enumerate(row[: len(source.columns)]):
                value = cell.value
                if value is None:
                    continue
                code, text = cell.number_format, isinstance(value, str)
                if code != "General" or (text and value[:1] in ("=", "#")):
                    value = WriteOnlyCell(ws, value=value)
                    if text:
                        value.data_type = "e" if cell.data_type == "e" else "s"  # un texto que empieza por «=» no es una fórmula
                    if code != "General":
                        value.number_format = code
                values[source.columns[i]] = value
            if all(v is None for v in values):
                continue
            count += 1
            if count > EXCEL_ROWS:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"excel_rows:{count}>{EXCEL_ROWS}")
            ws.append(values + tags)
            if not count % 5000:
                ctx.report(0.3 + 0.7 * min(1, count / max(total, count)), None)
    if o.encabezado and count > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(columns.titles) + len(extra))}{count}"
    name = _name(ctx)
    dst = ctx.output(name)
    out.save(dst)
    for book in books:
        book.close()

    notes = [t["rows"].format(rows=count - bool(o.encabezado), sheets=len(used))]
    if partial := columns.partial(len(used)):
        notes.append(t["partial"].format(names=listed(partial, ctx.locale)))
    if left_out:
        notes.append(t["others"].format(n=len(left_out), names=listed(left_out, ctx.locale)))
    if above:
        notes.append(t["above"].format(names=listed(list(dict.fromkeys(above)), ctx.locale)))
    if unsaved:
        notes.append(t["formulas"].format(n=unsaved))
    return [{"path": str(dst), "name": name, "note": " ".join(notes)}]


def _name(ctx: ToolContext) -> str:
    return "libros-unidos.xlsx" if ctx.locale != "en" else "merged-workbooks.xlsx"


def run(ctx: ToolContext) -> list[dict]:
    if len(ctx.inputs) < 2:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "merge_one")
    ctx.work.mkdir(parents=True, exist_ok=True)
    table = ctx.options.resultado == "tabla"
    paths, total = [], 0
    for n, inp in enumerate(ctx.inputs):  # antes de leer ninguno: LibreOffice y los textos no caben a la vez en la memoria
        ctx.report(0.3 * n / len(ctx.inputs), None)
        path = _as_xlsx(ctx, inp, n, ctx.options.encabezado or not table)
        with zipfile.ZipFile(path) as zf:
            total += sum(i.file_size for i in zf.infolist() if i.filename.endswith(".xml") and not STREAMED.search(i.filename))
        if total > MAX_XML:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "merge_text")
        paths.append(path)
    if table:
        return _table(ctx, paths)
    books = [Book(path, inp.name) for path, inp in zip(paths, ctx.inputs, strict=True)]
    merger = Books(books[0], ctx.work)
    merger.merge(books[1:], lambda k: ctx.report(0.3 + 0.6 * k / len(books), None))
    name = _name(ctx)
    dst = ctx.output(name)
    merger.save(dst)
    for book in books:
        book.zf.close()
    return [{"path": str(dst), "name": name, "note": None}]
