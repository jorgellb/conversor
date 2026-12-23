"""Endereza las páginas escaneadas torcidas antes del OCR de Docling.

Con un par de grados de inclinación, Tesseract toma por imagen párrafos enteros y los pierde sin avisar: de un contrato
escaneado desaparecían dos cláusulas. ocr-pdf ya endereza; aquí se gira el contenido de la página dentro del PDF, sin
volver a convertir la imagen, y solo en las páginas sin texto.
"""
from __future__ import annotations

import logging
import math
from pathlib import Path

import pikepdf
from billiard.exceptions import SoftTimeLimitExceeded

log = logging.getLogger("worker")

MAX_ANGLE = 6.0
MIN_ANGLE = 0.3
MIN_GAIN = 1.15  # cuánto más nítidas han de quedar las líneas para tocar la página
HEIGHT = 1000


def _sharpness(image, angle: float) -> float:
    """Lo marcadas que quedan las líneas de texto al girar la imagen: con las letras en horizontal, las filas de tinta y las
    de blanco se alternan de golpe."""
    turned = image.rotate(angle, resample=2, fillcolor=0) if angle else image
    rows = turned.resize((1, turned.height), 4).tobytes()
    return float(sum((a - b) ** 2 for a, b in zip(rows, rows[1:], strict=False)))


def skew(image) -> float:
    """Grados que hay que girar la imagen (en sentido antihorario) para que las líneas queden horizontales; 0 si no se ve."""
    from PIL import ImageOps

    gray = ImageOps.autocontrast(image.convert("L"), cutoff=1)
    gray = gray.resize((max(1, round(gray.width * HEIGHT / gray.height)), HEIGHT))
    margin = round(0.05 * min(gray.size))
    ink = gray.crop((margin, margin, gray.width - margin, gray.height - margin)).point(lambda v: 255 if v < 120 else 0)
    flat = _sharpness(ink, 0.0)
    if not flat:
        return 0.0
    steps = [k / 2 for k in range(round(-2 * MAX_ANGLE), round(2 * MAX_ANGLE) + 1)]
    best = max(steps, key=lambda a: _sharpness(ink, a))
    best = max((best + k / 10 for k in range(-4, 5)), key=lambda a: _sharpness(ink, a))
    if abs(best) < MIN_ANGLE or abs(best) >= MAX_ANGLE or _sharpness(ink, best) < MIN_GAIN * flat:
        return 0.0
    return best


def straighten(src: Path, work: Path) -> Path:
    """El PDF con sus páginas escaneadas derechas, o el mismo si no hay ninguna torcida."""
    import pypdfium2 as pdfium

    angles: dict[int, float] = {}
    try:
        doc = pdfium.PdfDocument(str(src))
        try:
            for i in range(len(doc)):
                page = doc[i]
                text = page.get_textpage()
                scanned = len(text.get_text_range(0, 60).strip()) < 20
                text.close()
                if scanned:
                    height = page.get_height()
                    angle = skew(page.render(scale=min(2.0, 1.2 * HEIGHT / height)).to_pil())
                    if angle:
                        angles[i] = angle
                page.close()
        finally:
            doc.close()
        if not angles:
            return src
        dst = work / f"{src.stem}-derecho.pdf"
        with pikepdf.open(src) as pdf:
            for i, angle in angles.items():
                page = pdf.pages[i]
                left, bottom, right, top = (float(v) for v in page.mediabox)
                x, y = (left + right) / 2, (bottom + top) / 2
                c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
                matrix = (c, s, -s, c, x - c * x + s * y, y - s * x - c * y)
                page.contents_add(("q " + " ".join(f"{v:.6f}" for v in matrix) + " cm\n").encode(), prepend=True)
                page.contents_add(b"\nQ")
            pdf.save(dst)
        return dst
    except SoftTimeLimitExceeded:
        raise
    except Exception:  # noqa: BLE001 - es una mejora, nunca un motivo para fallar
        log.warning("páginas sin enderezar", exc_info=True)
        return src
