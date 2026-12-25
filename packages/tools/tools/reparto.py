"""Lo que comparten las herramientas de dividir (CSV, Excel, PowerPoint y Word): qué va en cada archivo y cómo se llama."""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.options import parse_page_ranges
from tools.base import ToolContext, derived_name, with_batch_zip, zip_files

MAX_PARTS = 500
LISTED = 20  # con más, solo el ZIP: nadie descarga cien archivos de uno en uno
FORBIDDEN = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]+')  # lo que Windows no admite en el nombre de un archivo
EMPTY = {"es": "sin valor", "en": "no value"}


def find_column(titles: list[str], wanted: str) -> int:
    """La columna que se pide por su título («Provincia»), su letra («C») o su número («3»)."""
    name = " ".join(wanted.split()).casefold()
    if not name:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "split_column_missing")
    clean = [" ".join(t.split()).casefold() for t in titles]
    if name in clean:
        return clean.index(name)
    place = -1
    if name.isdecimal():
        place = int(name) - 1
    elif re.fullmatch(r"[a-z]{1,3}", name):
        for letter in name:
            place = (place + 1) * 26 + ord(letter) - 97
    if 0 <= place < len(titles):
        return place
    shown = ", ".join(t.strip() for t in titles if t.strip())[:300]
    raise ToolError(ErrorCode.INVALID_OPTIONS, f"split_column:{wanted.replace('>', ' ').strip()[:60]}>{shown or '—'}")


def ranges(text: str, total: int) -> list[tuple[str, list[int]]]:
    """«1-5, 8, 12-»: cada tramo en un archivo, que se llama como él."""
    found = []
    for part in filter(None, (x.strip() for x in re.split(r"[,;\n]", text))):
        try:
            places = parse_page_ranges(part, total)
        except ValueError as exc:
            raise ToolError(ErrorCode.INVALID_OPTIONS, str(exc)) from exc
        whole = places == list(range(places[0], places[-1] + 1))
        found.append((part if not whole else f"{places[0] + 1}-{places[-1] + 1}" if len(places) > 1 else str(places[0] + 1), places))
    if not found:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "split_ranges")
    return found


class Share:
    """A qué archivo va cada fila. Se le enseñan todas (`see`) y después dice el de cada una (`part`), en el mismo orden."""

    def __init__(self, options, locale: str):
        self.o, self.locale = options, locale
        self.rows = 0
        self.names: dict[str, int] = {}
        self.labels: list[str] = []

    def see(self, value: str = "") -> int:
        """Cuenta una fila. Al repartir por una columna dice ya a qué archivo va."""
        self.rows += 1
        if self.o.modo != "columna":
            return 0
        key = self._key(value)
        if key not in self.names:
            self.names[key] = len(self.labels)
            self.named(value)
        return self.names[key]

    def named(self, value: str) -> None:
        """Un archivo más, que se llama como ese valor."""
        self.labels.append(self._label(value))
        self._check(len(self.labels))

    def ready(self) -> Callable[[int, str], int]:
        """El reparto, ya contadas las filas."""
        if not self.rows:
            raise ToolError(ErrorCode.CORRUPT_FILE, "split_empty")
        if self.o.modo == "columna":
            return lambda _n, value: self.names[self._key(value)]
        count = min(self.o.partes, self.rows) if self.o.modo == "partes" else -(-self.rows // self.o.filas)
        self._check(count)
        self.labels = [str(n).zfill(len(str(count))) for n in range(1, count + 1)]
        if self.o.modo == "partes":
            return lambda n, _value: n * count // self.rows
        return lambda n, _value: n // self.o.filas

    def outputs(self, ctx: ToolContext, original: str, ext: str) -> list[dict]:
        """Los archivos del reparto, vacíos: así dos nombres que se quedan iguales sin tildes no son el mismo."""
        made = []
        for label in self.labels:
            name = derived_name(original, f"-{label}", ext)
            path = ctx.output(name)
            path.touch()
            made.append({"path": str(path), "name": name, "note": None})
        return made

    def _check(self, count: int) -> None:
        if count > MAX_PARTS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"split_parts:{count}>{MAX_PARTS}")

    @staticmethod
    def _key(value: str) -> str:
        """«Madrid», «MADRID » y «madrid» van juntas: en Windows y en un Mac serían, además, el mismo archivo."""
        return " ".join(FORBIDDEN.sub(" ", value).split()).casefold().rstrip(".")

    def _label(self, value: str) -> str:
        clean = " ".join(FORBIDDEN.sub(" ", value).split())[:60].strip(" .") or EMPTY.get(self.locale, EMPTY["es"])
        taken, new, n = {x.casefold() for x in self.labels}, clean, 2
        while new.casefold() in taken:  # dos valores largos que empiezan igual
            new, n = f"{clean} ({n})", n + 1
        return new


NOTES = {
    "es": {"rows": "{rows} filas repartidas en {files} archivos.", "one": "Todas las filas van en un archivo: no había nada que dividir."},
    "en": {"rows": "{rows} rows split into {files} files.", "one": "All the rows go in one file: there was nothing to split."},
}


def handed_over(ctx: ToolContext, original: str, outputs: list[dict], note: str) -> list[dict]:
    """Los archivos y su ZIP o, si son muchos, solo el ZIP."""
    name = derived_name(original, "-dividido" if ctx.locale != "en" else "-split", "zip")
    if len(outputs) <= LISTED:
        outputs[0]["note"] = note
        return with_batch_zip(ctx, outputs, name)
    dst = ctx.output(name)
    zip_files([(Path(o["path"]), o["name"]) for o in outputs], dst)
    for o in outputs:
        Path(o["path"]).unlink(missing_ok=True)
    return [{"path": str(dst), "name": name, "note": note}]


def summary(ctx: ToolContext, rows: int, files: int) -> str:
    return NOTES.get(ctx.locale, NOTES["es"])["rows" if files > 1 else "one"].format(rows=rows, files=files)
