"""Abrir un PDF con PDFium aunque esté algo roto (D-282)."""
from __future__ import annotations

import io

from core.errors import ErrorCode, ToolError

MAX_REPAIR_BYTES = 300 * 1024 * 1024


def pdfium_doc(path, password: str | None = None):
    """`PdfDocument` de `path`. qpdf rehace la tabla de objetos de los PDF cortados o mal escritos y PDFium no siempre: si
    PDFium no puede, se le da la copia que escribe qpdf, que ya abrió las demás comprobaciones de la herramienta."""
    import pypdfium2 as pdfium

    from tools.pdf.common import locked, open_any

    try:
        return pdfium.PdfDocument(str(path), password=password or None)
    except pdfium.PdfiumError as exc:
        # Con «ñ» o «€», PDFium no prueba todas las formas de escribirla y `open_any` sí.
        if "password" in str(exc).lower() and (not password or password.isascii()):
            raise locked(path, password) from exc
    import pikepdf

    buf = io.BytesIO()
    try:
        with open_any(path, password) as pdf:
            if not len(pdf.pages):
                raise ToolError(ErrorCode.CORRUPT_FILE, "pdf")
            pdf.save(buf, encryption=False)
        if buf.tell() > MAX_REPAIR_BYTES:
            raise ToolError(ErrorCode.CORRUPT_FILE, "pdf")
        return pdfium.PdfDocument(buf.getvalue())
    except pikepdf.PasswordError as exc:
        raise locked(path, password) from exc
    except (pikepdf.PdfError, pdfium.PdfiumError, RuntimeError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "pdf") from exc
