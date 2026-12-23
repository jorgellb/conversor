"""Comprobación común de las entradas antes de la herramienta (D-351): archivos vacíos, cortados o sin páginas.

La subida ya mira el tipo real por la cabecera (`core.filetype`), pero un archivo cortado conserva la cabecera buena y
llegaba al motor: LibreOffice leía un .doc cortado como texto y sacaba cientos de páginas de basura, y un PDF sin páginas
salía «convertido» sin nada dentro. Aquí se corta antes, con el nombre del archivo en el detalle.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from core.errors import ErrorCode, ToolError, file_detail
from core.filetype import OLE2, OLE2_FAMILY, family_of

# Contenedores ZIP por su extensión: si el índice del final no está, el archivo está cortado.
ZIP_CONTAINERS = {"docx", "xlsx", "pptx", "odt", "ods", "odp", "odg", "epub", "vsdx", "3mf", "cbz", "kmz", "usdz", "mxl"}
FREE = 0xFFFFFFFF


def ole2_truncated(path: Path) -> bool:
    """Si a un documento OLE2 (DOC, XLS, PPT, MSG…) le faltan sectores que su propia tabla FAT da por usados.

    El archivo es una cabecera de 512 bytes y sectores numerados; la FAT dice cuáles están ocupados. Se leen las hojas de
    la FAT que caben en la cabecera (DIFAT, hasta 109) y se busca el sector ocupado más alto: si el archivo no llega a él,
    se ha cortado. Sin descomprimir ni leer nada más que la FAT."""
    size = path.stat().st_size
    with open(path, "rb") as f:
        head = f.read(512)
        if len(head) < 512 or not head.startswith(OLE2):
            return True
        shift = int.from_bytes(head[0x1E:0x20], "little")
        if shift not in (9, 12):
            return True
        sector = 1 << shift
        fat_sectors = [int.from_bytes(head[0x4C + 4 * i:0x50 + 4 * i], "little") for i in range(109)]
        fat_sectors = [s for s in fat_sectors if s < 0xFFFFFFFA]
        if not fat_sectors:
            return True
        highest = max(fat_sectors)
        per = sector // 4
        for n, fs in enumerate(fat_sectors):
            offset = (fs + 1) * sector
            if offset + sector > size:
                return True
            f.seek(offset)
            raw = f.read(sector)
            for i in range(per - 1, -1, -1):
                if int.from_bytes(raw[4 * i:4 * i + 4], "little") != FREE:
                    highest = max(highest, n * per + i)
                    break
        # El sector n empieza en (n + 1) × tamaño; el último puede venir incompleto si es de la cola del flujo.
        return (highest + 1) * sector + 1 > size


def pdf_pages(path: Path) -> int | None:
    """Páginas del PDF, o None si no se puede saber sin contraseña o sin repararlo (lo decide la herramienta)."""
    import pikepdf

    try:
        with pikepdf.open(path) as pdf:
            return len(pdf.pages)
    except (pikepdf.PasswordError, pikepdf.PdfError, RuntimeError, ValueError):
        return None


def check_input(path: Path, name: str, ext: str, repair: bool = False) -> None:
    """Lanza `ToolError` con el nombre del archivo si está vacío, cortado o sin páginas. Con `repair`, un PDF sin páginas sigue
    adelante: recuperarlas es el trabajo de reparar-pdf."""
    ext = (ext or Path(name).suffix.lstrip(".")).lower()
    if path.stat().st_size == 0:
        raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_empty", name))
    if ext in ZIP_CONTAINERS or (family_of(ext) == "zip" and ext != "zip"):
        if not zipfile.is_zipfile(path):
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", name))
    elif ext in OLE2_FAMILY or ext == "ole2":
        if ole2_truncated(path):
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("file_damaged", name))
    elif ext == "pdf":
        pages = pdf_pages(path)
        if pages == 0 and not repair:
            raise ToolError(ErrorCode.CORRUPT_FILE, file_detail("pdf_no_pages", name))
        if pages is None:
            from tools.pdf.common import foreign_lock

            if foreign_lock(path):
                raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, file_detail("pdf_certificate", name))


def check_inputs(ctx) -> None:
    for inp in ctx.inputs:
        check_input(inp.path, inp.name, inp.ext, repair=ctx.tool == "reparar-pdf")


def named_damage(code: str, detail: str | None, inputs, path: Path | None = None) -> str | None:
    """Detalle con el nombre para un «archivo dañado» genérico de un trabajo con una sola entrada: la persona sabe cuál
    es y qué hacer («Reparar PDF» si es un PDF). Los detalles que ya tienen su propio texto se quedan como están. Con
    varios PDF, dice también cuál (`path`) no se abre con la contraseña."""
    from core.errors import DETAILS

    if code == ErrorCode.WRONG_PASSWORD and not detail and len(inputs) > 1:
        return next((file_detail("pdf_wrong_password", i.name) for i in inputs if i.path == path), None)
    if code != ErrorCode.CORRUPT_FILE or len(inputs) != 1:
        return detail
    if detail and detail.partition(":")[0] in DETAILS:
        return detail
    inp = inputs[0]
    key = "pdf_damaged" if (inp.ext or "").lower() == "pdf" else "file_damaged"
    return file_detail(key, inp.name)
