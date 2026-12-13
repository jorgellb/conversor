"""Utilidades PDF comunes: apertura con contraseña, límites de páginas y lotes."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pikepdf

from core.errors import ErrorCode, ToolError
from tools.base import with_batch_zip  # noqa: F401 - lo importan de aquí las herramientas de PDF


def mend_trailer(pdf: pikepdf.Pdf) -> pikepdf.Pdf:
    """Un PDF cortado pierde el trailer; qpdf lo rehace solo con /Root y, al guardar con flujos de objetos, escribía la
    tabla sin /Size: el resultado no se podía abrir (D-351). Con la clave puesta, qpdf escribe el valor correcto."""
    if "/Size" not in pdf.trailer:
        pdf.trailer.Size = 0
    return pdf


def _rebuilt(pdf: pikepdf.Pdf) -> bool:
    """Si qpdf ha tenido que rehacer la tabla de objetos al abrirlo (PDF cortado o mal escrito)."""
    return "/Size" not in pdf.trailer or any("file is damaged" in w for w in pdf.get_warnings())


def is_rebuilt(path: Path) -> bool:
    """Si el PDF solo se abre rehaciendo su tabla de objetos; False si no se puede saber (contraseña, ilegible)."""
    try:
        with pikepdf.open(path) as pdf:
            return _rebuilt(pdf)
    except (pikepdf.PasswordError, pikepdf.PdfError):
        return False


def sound_copy(path: Path, dst: Path) -> Path:
    """Para los motores externos (OCRmyPDF, pdftocairo), que no siempre rehacen un PDF cortado como qpdf: la copia que
    escribe qpdf si ha tenido que repararlo; si no, el mismo archivo (D-351)."""
    try:
        with pikepdf.open(path) as pdf:
            if not _rebuilt(pdf):
                return path
            mend_trailer(pdf).save(dst)
        return dst
    except (pikepdf.PasswordError, pikepdf.PdfError):
        return path


def _open(path: Path, password: str | None) -> pikepdf.Pdf:
    """RC4 y AES-128 codifican la contraseña en Latin-1 y AES-256 en UTF-8: con «ñ» o acentos se prueban las dos (D-277)."""
    try:
        return mend_trailer(pikepdf.open(path, password=password or ""))
    except pikepdf.PasswordError:
        if not password or password.isascii():
            raise
        try:
            latin = password.encode("latin-1")
        except UnicodeEncodeError:
            raise
        return mend_trailer(pikepdf.open(path, password=latin))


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
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{len(pdf.pages)}>{max_pages}")
        yield pdf
    finally:
        pdf.close()
