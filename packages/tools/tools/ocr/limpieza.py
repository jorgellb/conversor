"""Limpieza de escaneos para ocr-pdf con Pillow (D-277).

OCRmyPDF 17 ya no trae `--remove-background`, y `--clean` necesita unpaper, que arrastra FFmpeg (prohibido en la imagen).
Este módulo es además el complemento de OCRmyPDF que limpia la imagen que lee Tesseract, sin tocar la de la página.
"""
from __future__ import annotations

from pathlib import Path

from ocrmypdf import hookimpl
from PIL import Image, ImageChops, ImageFilter

DPI = 300


@hookimpl
def filter_ocr_image(page, image: Image.Image) -> Image.Image:
    """Quita el punteado del escaneo antes de reconocer el texto."""
    if image.mode not in ("L", "RGB"):
        image = image.convert("L")
    return image.filter(ImageFilter.MedianFilter(3))


def whiten(img: Image.Image) -> Image.Image:
    """Aclara la página lo que le falta al fondo para ser blanco (papel amarillento, sombras); la tinta queda oscura."""
    img = img.convert("RGB")
    small = img.resize((max(1, img.width // 16), max(1, img.height // 16)), Image.Resampling.BOX)
    back = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(3)).resize(img.size, Image.Resampling.BILINEAR)
    return ImageChops.add(img, ImageChops.invert(back))


def remove_background(src: Path, dst: Path, max_pixels: int) -> int:
    """Blanquea el fondo de las páginas escaneadas (sin texto). Devuelve cuántas ha cambiado."""
    from tools.pdf import raster
    from tools.pdf.common import open_pdf

    done = 0
    doc = raster.open_doc(src)
    try:
        with open_pdf(src, None) as pdf:
            for i, page in enumerate(pdf.pages):
                text = doc[i].get_textpage()
                digital = text.count_chars() > 0
                text.close()
                if digital:
                    continue
                w, h = doc[i].get_size()
                dpi = min(DPI, 72 * (max_pixels / max(1.0, w * h)) ** 0.5 * 0.99)
                raster.replace_with_image(pdf, page, whiten(raster.render(doc, i, dpi, max_pixels, draw_annots=False)))
                done += 1
            pdf.save(dst)
    finally:
        doc.close()
    return done
