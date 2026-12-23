"""Pasar a PDF cualquier archivo convertible (las partes se unen con `tools.paginas.join`).

Lo usan los adjuntos de eml-a-pdf y msg-a-pdf y solicitud-de-empleo-pdf (F2). Office va por la ruta LibreOffice de
`gotenberg` (sin red); las imágenes, con img2pdf sin recomprimir los JPEG.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.filetype import detect, normalize_ext
from core.zipguard import check_zip
from tools.base import ToolContext
from tools.pdf.imagen import a4_layout, image_blob, images_pdf
from tools.office import gotenberg
from tools.office.office_a_pdf import lo_fields, prepared, readable
from tools.office.specs import OfficeOptions

IMAGES = {"jpg", "png", "gif", "bmp", "tiff", "webp"}
OFFICE = {"doc", "docx", "odt", "rtf", "txt", "xls", "xlsx", "ods", "csv", "ppt", "pptx", "pps", "odp", "odg"}


def image_to_pdf(src: Path, ext: str, dst: Path, max_pixels: int) -> Path:
    """Imagen en una página A4 (encajada); los JPEG, PNG, TIFF y GIF entran sin recomprimir."""
    dst.write_bytes(images_pdf(image_blob(src, max_pixels), a4_layout()))
    return dst


def to_pdf(ctx: ToolContext, src: Path, name: str, key: str) -> Path | None:
    """PDF del archivo o `None` si no es convertible. `key` hace únicos los archivos intermedios."""
    declared = normalize_ext(Path(name).suffix)
    found = detect(src, declared)
    real = found.ext if found else ""
    if real == "pdf":
        return src
    dst = ctx.work / f"parte-{key}.pdf"
    if real in IMAGES:
        return image_to_pdf(src, real, dst, ctx.settings.IMAGE_MAX_PIXELS)
    office_ext = real if real in OFFICE else declared if (found and found.family in ("ole2", "text", "zip") and declared in OFFICE) else None
    if office_ext is None:
        return None
    if zipfile.is_zipfile(src):
        check_zip(src)
    src, office_ext = prepared(ctx, *readable(ctx, src, office_ext))
    dst.write_bytes(gotenberg.libreoffice(ctx.settings.GOTENBERG_URL, src, f"documento.{office_ext}", lo_fields(OfficeOptions(), None)))
    return dst
