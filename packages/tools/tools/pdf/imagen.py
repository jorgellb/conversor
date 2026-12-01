"""Imágenes sueltas a PDF con img2pdf, para todas las herramientas que lo hacen (D-277).

Los JPEG, PNG, TIFF y GIF entran sin recomprimir. Lo demás pasa a PNG ya girado según su EXIF y con su transparencia. Un
MPO (el JPEG de los móviles con una segunda imagen) entra solo con la primera.
"""
from __future__ import annotations

import io
from pathlib import Path

import img2pdf
from PIL import Image, ImageOps

from core.errors import ErrorCode, ToolError
from tools.base import open_image

NATIVE = {"JPEG", "PNG", "TIFF", "GIF"}


def image_blob(path: Path, max_pixels: int) -> bytes:
    """Los bytes que se dan a img2pdf. Un archivo cortado o ilegible es CORRUPT_FILE, no un fallo interno."""
    with open_image(path, max_pixels) as img:
        try:
            if img.format == "JPEG":
                return path.read_bytes()
            img.load()
            if img.format in NATIVE:
                return path.read_bytes()
            buf = io.BytesIO()
            if img.format == "MPO":
                ImageOps.exif_transpose(img).convert("RGB").save(buf, format="JPEG", quality=95, subsampling=0)
                return buf.getvalue()
            img = ImageOps.exif_transpose(img)
            alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
            img.convert("RGBA" if alpha else "RGB").save(buf, format="PNG")
            return buf.getvalue()
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, "Imagen no válida") from exc


def images_pdf(blobs: list[bytes] | bytes, layout=None) -> bytes:
    """`img2pdf.convert` con los errores del usuario traducidos. Una orientación EXIF no válida (0) se ignora."""
    extra = {"layout_fun": layout} if layout is not None else {}
    try:
        return img2pdf.convert(blobs, rotation=img2pdf.Rotation.ifvalid, **extra)
    except img2pdf.NegativeDimensionError as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "El margen no deja sitio para la imagen") from exc
    except (img2pdf.ImageOpenError, OSError, SyntaxError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "Imagen no válida") from exc
    except ValueError as exc:
        if "page size" in str(exc).lower():
            raise ToolError(ErrorCode.INVALID_OPTIONS, "image_page_size") from exc
        raise ToolError(ErrorCode.ENGINE_FAILED, type(exc).__name__) from exc
    except (img2pdf.PdfTooLargeError, img2pdf.JpegColorspaceError, img2pdf.UnsupportedColorspaceError) as exc:
        raise ToolError(ErrorCode.ENGINE_FAILED, type(exc).__name__) from exc


def a4_layout():
    return img2pdf.get_layout_fun(pagesize=(img2pdf.mm_to_pt(210), img2pdf.mm_to_pt(297)), fit=img2pdf.FitMode.into, auto_orient=True)
