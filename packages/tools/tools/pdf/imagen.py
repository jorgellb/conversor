"""Imágenes sueltas a PDF con img2pdf, para todas las herramientas que lo hacen (D-277).

Los JPEG, PNG, TIFF y GIF entran sin recomprimir. Lo demás pasa a PNG ya girado según su EXIF y con su transparencia. De un
JPEG o un MPO (el de los móviles con una segunda imagen) solo entran la imagen, su perfil de color y su giro: ni la ubicación
ni los datos de la cámara pasan al PDF (D-373).
"""
from __future__ import annotations

import io
from pathlib import Path

import img2pdf
from PIL import Image, ImageOps

from core.errors import ErrorCode, ToolError
from tools.base import open_image
from tools.pdf.muestras import strip_jpeg

NATIVE = {"JPEG", "PNG", "TIFF", "GIF"}


MIRRORED = (2, 4, 5, 7)
NEEDED = (0x0112, 0x011A, 0x011B, 0x0128)  # lo que img2pdf mira del EXIF: el giro y los ppp, que dan el tamaño de la hoja


def _jpeg_blob(img: Image.Image, data: bytes) -> bytes:
    turn = img.getexif().get(0x0112, 1)
    if turn in MIRRORED:  # las de algunas cámaras frontales: img2pdf no sabe voltearlas y salían del revés
        buf = io.BytesIO()
        ImageOps.exif_transpose(img).save(buf, format="JPEG", quality=95, subsampling=0, icc_profile=img.info.get("icc_profile"))
        return buf.getvalue()
    bare = strip_jpeg(data)
    if bare is None:
        return data
    exif = Image.Exif()
    exif.update({tag: value for tag, value in img.getexif().items() if tag in NEEDED})
    if not exif:
        return bare
    block = exif.tobytes()
    return bare[:2] + b"\xff\xe1" + (len(block) + 2).to_bytes(2, "big") + block + bare[2:]


def image_blob(path: Path, max_pixels: int) -> bytes:
    """Los bytes que se dan a img2pdf. Un archivo cortado o ilegible es CORRUPT_FILE, no un fallo interno."""
    with open_image(path, max_pixels) as img:
        try:
            if img.format in ("JPEG", "MPO"):
                return _jpeg_blob(img, path.read_bytes())
            img.load()
            if img.format in NATIVE:
                return path.read_bytes()
            buf = io.BytesIO()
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
        raise ToolError(ErrorCode.INVALID_OPTIONS, "image_margin") from exc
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
