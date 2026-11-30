"""Abrir un PDF con PDFium aunque esté algo roto (D-282)."""
from __future__ import annotations

import io

from core.errors import ErrorCode, ToolError

MAX_REPAIR_BYTES = 300 * 1024 * 1024


def pdfium_doc(path, password: str | None = None):
    """`PdfDocument` de `path`. qpdf rehace la tabla de objetos de los PDF cortados o mal escritos y PDFium no siempre: si
    PDFium no puede, se le da la copia que escribe qpdf, que ya abrió las demás comprobaciones de la herramienta."""
    import pypdfium2 as pdfium

    try:
        return pdfium.PdfDocument(str(path), password=password or None)
    except pdfium.PdfiumError as exc:
        text = str(exc).lower()
        if "password" in text or "security" in text:
            raise ToolError(ErrorCode.WRONG_PASSWORD if password else ErrorCode.PASSWORD_REQUIRED) from exc
    import pikepdf

    buf = io.BytesIO()
    try:
        with pikepdf.open(path, password=password or "") as pdf:
            if not len(pdf.pages):
                raise ToolError(ErrorCode.CORRUPT_FILE, "pdf")
            pdf.save(buf, encryption=False)
        if buf.tell() > MAX_REPAIR_BYTES:
            raise ToolError(ErrorCode.CORRUPT_FILE, "pdf")
        return pdfium.PdfDocument(buf.getvalue())
    except pikepdf.PasswordError as exc:
        raise ToolError(ErrorCode.WRONG_PASSWORD if password else ErrorCode.PASSWORD_REQUIRED) from exc
    except (pikepdf.PdfError, pdfium.PdfiumError, RuntimeError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "pdf") from exc
