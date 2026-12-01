"""Utilidades PDF comunes: apertura con contraseña, límites de páginas y lotes."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pikepdf

from core.errors import ErrorCode, ToolError
from tools.base import with_batch_zip  # noqa: F401 - lo importan de aquí las herramientas de PDF


def _open(path: Path, password: str | None) -> pikepdf.Pdf:
    """RC4 y AES-128 codifican la contraseña en Latin-1 y AES-256 en UTF-8: con «ñ» o acentos se prueban las dos (D-277)."""
    try:
        return pikepdf.open(path, password=password or "")
    except pikepdf.PasswordError:
        if not password or password.isascii():
            raise
        try:
            latin = password.encode("latin-1")
        except UnicodeEncodeError:
            raise
        return pikepdf.open(path, password=latin)


@contextmanager
def open_pdf(path: Path, password: str | None, max_pages: int | None = None):
    try:
        pdf = _open(path, password)
    except pikepdf.PasswordError as exc:
        raise ToolError(ErrorCode.WRONG_PASSWORD if password else ErrorCode.PASSWORD_REQUIRED) from exc
    except pikepdf.PdfError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE) from exc
    try:
        if max_pages is not None and len(pdf.pages) > max_pages:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"{len(pdf.pages)} páginas; límite {max_pages}")
        yield pdf
    finally:
        pdf.close()
