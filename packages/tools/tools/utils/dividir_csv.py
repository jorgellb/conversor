"""dividir-csv (D-483): las filas de un CSV en varios, por número de filas, en partes iguales o según el valor de una columna.

Cada fila se copia byte a byte, sin volver a escribirla: siguen igual las comillas, los decimales, la codificación y los ceros a la
izquierda. Se lee dos veces y por líneas, así que da igual lo que ocupe. Los signos que cortan un CSV son los mismos en UTF-8 y en
las tablas de un byte; leído como Latin-1, cada carácter es un byte y no se pierde ninguno.
"""
from __future__ import annotations

import csv
import re
from collections.abc import Iterator
from pathlib import Path

from core.errors import ErrorCode, ToolError, file_detail
from tools.base import ToolContext
from tools.reparto import Share, find_column, handed_over, summary
from tools.utils.datos import BOMS, SEPARATOR, decode, sniff_separator, table_start

SAMPLE = 1 << 20
WIDE = ("utf-16", "utf-32")
LOST = 2000  # líneas dentro de unas mismas comillas a partir de las que se da por hecho que falta la de cierre


class Unclosed(Exception):
    """Unas comillas que no se cierran se llevarían el resto del archivo en una sola fila."""


class Table:
    """Un CSV leído fila a fila, con el texto de cada una tal como está."""

    def __init__(self, path: Path):
        self.path = path
        with path.open("rb") as f:
            head = f.read(SAMPLE)
        if not head.strip():
            raise ToolError(ErrorCode.CORRUPT_FILE, "split_empty")
        wide = next((codec for bom, codec in BOMS if codec in WIDE and head.startswith(bom)), None)
        if wide:
            text, self.codec = head.decode(wide, "ignore"), wide
        else:
            cut = head.rfind(b"\n") + 1 if len(head) == SAMPLE else 0
            text, self.codec = decode(head[:cut] if cut else head)
            if self.codec == "utf-8" and len(head) == SAMPLE:
                self.codec = self._later_codec()
        self.wide = wide is not None
        self.bom = b"" if self.wide or not head.startswith(b"\xef\xbb\xbf") else head[:3]
        text = text.removeprefix("\ufeff")
        declared = re.match(r"sep=(.)\r?\n", text)
        self.declared = declared is not None  # «sep=;»: la escribe y la entiende Excel, y tiene que ir en cada archivo
        self.sep = declared[1] if declared else sniff_separator(text)
        self.newline = next((n for n in ("\r\n", "\n", "\r") if n in text), "\r\n")
        self.quoting = csv.QUOTE_MINIMAL
        self.loose = re.search(rf'{re.escape(self.sep)} +"', text) is not None  # «Ana, "hola, qué tal"» (D-380)

    def _later_codec(self) -> str:
        """Un archivo grande puede tener la primera tilde después de la muestra."""
        with self.path.open("rb") as f:
            for chunk in iter(lambda: f.readline(SAMPLE), b""):
                if not chunk.isascii():
                    return decode(chunk)[1]
        return "utf-8"

    def text(self, raw: str) -> str:
        """Un valor en letras: al leer, cada carácter es un byte."""
        return raw if self.wide else raw.encode("latin-1").decode("utf-8" if self.codec == "utf-8-sig" else self.codec, "replace")

    def raw(self, line: str) -> bytes:
        return line.encode("utf-16-le" if self.codec == "utf-16" else "utf-32-le" if self.wide else "latin-1")

    def start(self) -> bytes:
        return {"utf-16": b"\xff\xfe", "utf-32": b"\xff\xfe\x00\x00"}.get(self.codec, self.bom)

    def rows(self) -> Iterator[tuple[list[str], str]]:
        """Cada fila y su texto, con el salto de línea."""
        with self.path.open("r", encoding=self.codec if self.wide else "latin-1", newline="", errors="replace" if self.wide else None) as f:
            if self.bom:
                f.read(3)
            taken: list[str] = []

            def lines() -> Iterator[str]:
                for line in f:
                    taken.append(line)
                    if len(taken) > LOST:
                        raise Unclosed
                    yield line

            for row in csv.reader(lines(), delimiter=self.sep, quoting=self.quoting, skipinitialspace=self.loose):
                yield row, "".join(taken)
                taken.clear()


def _measure(ctx: ToolContext, table: Table) -> tuple[Share, int, str, int]:
    """El reparto, en qué fila empiezan los datos, lo que va encima en cada archivo y la columna por la que se reparte."""
    o = ctx.options
    share, first = Share(o, ctx.locale), []
    rows = table.rows()
    for row, text in rows:
        first.append((row, text))
        if len(first) >= 200:
            break
    begin = 1 if table.declared else 0
    head = begin + table_start([r for r, _ in first[begin:]]) if o.encabezado else begin - 1
    top = "".join(text for _, text in first[: head + 1])
    if top and not top.endswith(("\n", "\r")):
        top += table.newline
    column = 0
    if o.modo == "columna":
        titles = first[head][0] if o.encabezado and head < len(first) else [""] * max((len(r) for r, _ in first), default=0)
        column = find_column([table.text(t) for t in titles], o.columna)
    for row in (*(r for r, _ in first[head + 1:]), *(r for r, _ in rows)):
        if any(cell.strip() for cell in row):
            share.see(table.text(row[column]) if o.modo == "columna" and column < len(row) else "")
    return share, head + 1, top, column


def run(ctx: ToolContext) -> list[dict]:
    o, [inp] = ctx.options, ctx.inputs
    table = Table(inp.path)
    if o.separador != "auto":
        table.sep = SEPARATOR[o.separador]
    try:
        try:
            share, skip, top, column = _measure(ctx, table)
        except Unclosed:
            table.quoting = csv.QUOTE_NONE
            share, skip, top, column = _measure(ctx, table)
    except csv.Error as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", inp.name)) from exc
    part = share.ready()
    ext = Path(inp.name).suffix.lstrip(".").lower() or "csv"
    outputs = share.outputs(ctx, inp.name, ext)
    paths = [Path(out["path"]) for out in outputs]
    waiting: list[list[bytes]] = [[table.start(), table.raw(top)] for _ in paths]
    held = [0] * len(paths)

    def flush(k: int) -> None:
        with paths[k].open("ab") as out:  # se abre y se cierra: pueden ser quinientos a la vez
            out.write(b"".join(waiting[k]))
        waiting[k], held[k] = [], 0

    n = 0
    for i, (row, text) in enumerate(table.rows()):
        if i < skip or not any(cell.strip() for cell in row):
            continue
        k = part(n, table.text(row[column]) if o.modo == "columna" and column < len(row) else "")
        waiting[k].append(table.raw(text if text.endswith(("\n", "\r")) else text + table.newline))
        held[k] += len(text)
        if held[k] > 1 << 16:
            flush(k)
        n += 1
        if not n % 20_000:
            ctx.report(0.3 + 0.7 * n / share.rows, None)
    for k in range(len(paths)):
        flush(k)
    return handed_over(ctx, inp.name, outputs, summary(ctx, n, len(outputs)))
