"""Pages, Keynote y Numbers (7.3, D-406): el PDF que la propia aplicación dejó dentro, y por qué no se puede leer uno.

iWork '09 guarda en `QuickLook/Preview.pdf` el documento entero, hecho por la aplicación de Apple: es fiel, y LibreOffice no.
Desde 2013 solo guarda la primera página, en JPEG pequeño, que no sirve.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip

EXTENSIONS = {"pages", "key", "numbers"}
PREVIEW = "QuickLook/Preview.pdf"
MAX_PREVIEW = 200 * 1024 * 1024
LOCKED = {".iwph", ".iwpv2"}  # la pista y la comprobación de la contraseña, desde 2013


def own_pdf(path: Path) -> bytes | None:
    """El PDF que lleva dentro, si lo lleva, se abre y tiene páginas. Un documento puede ir dentro de una carpeta («X.key/…»)."""
    import pikepdf

    try:
        check_zip(path)
        with zipfile.ZipFile(path) as zf:
            name = next((n for n in zf.namelist() if n == PREVIEW or n.count("/") == 2 and n.endswith(f"/{PREVIEW}")), None)
            if name is None or zf.getinfo(name).file_size > MAX_PREVIEW:
                return None
            data = zf.read(name)
        with pikepdf.open(io.BytesIO(data)) as pdf:
            return data if len(pdf.pages) else None
    except (zipfile.BadZipFile, NotImplementedError, OSError, RuntimeError, ValueError, pikepdf.PdfError):
        return None


def locked(path: Path) -> bool:
    """¿Tiene contraseña? El de '09 lleva el documento con un método de compresión que no es de ZIP."""
    try:
        with zipfile.ZipFile(path) as zf:
            return any(info.filename.rsplit("/", 1)[-1] in LOCKED
                       or info.filename.rsplit("/", 1)[-1].startswith("index.") and info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                       for info in zf.infolist())
    except (zipfile.BadZipFile, OSError, ValueError):
        return False


def explained(path: Path, exc: ToolError) -> ToolError:
    """El fallo del motor, con lo que puede hacer la persona."""
    if exc.code != ErrorCode.ENGINE_FAILED:
        return exc
    if not zipfile.is_zipfile(path):
        return ToolError(ErrorCode.CORRUPT_FILE, "no es un ZIP de iWork")
    return ToolError(ErrorCode.UNSUPPORTED_FORMAT, "iwork_locked" if locked(path) else "iwork_unreadable")
