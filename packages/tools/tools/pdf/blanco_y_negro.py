"""Una página en blanco y negro puro (D-438): las letras y las líneas, con un corte limpio, y las fotos y los degradados, con puntos.

Con un corte para todo, una foto es una mancha negra; con puntos para todo, las letras salen sucias. Antes de cortar, el papel
fotografiado con más luz por un lado que por otro se iguala: si no, media página sale negra.

Se decide por celdas de 1,4 mm, que es lo que permite tardar décimas por página.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

THRESHOLD = 160
CELLS_PER_INCH = 18
SOFT_STEP = 14  # lo que cambia como mucho un tono de foto de un punto al de al lado; el borde de una letra cambia más


def page_bits(img: Image.Image, dpi: float) -> Image.Image:
    gray = img.convert("L")
    cell = max(4, round(dpi / CELLS_PER_INCH))
    if min(gray.size) < 6 * cell:
        return _cut(gray)
    gray = _even_paper(gray, cell)
    bits, photo = _cut(gray), _photos(gray, cell)
    if photo is not None:
        bits.paste(gray.convert("1"), (0, 0), photo)
    return bits


def _cut(gray: Image.Image) -> Image.Image:
    return gray.point(lambda v: 255 if v > THRESHOLD else 0, mode="1")


def _bands(gray: Image.Image, cell: int):
    """La página en franjas de 32 celdas de alto, sin lo que sobra por la derecha y por abajo: (primera fila, última, puntos).
    De una vez, las cuentas de una página de 50 megapíxeles ocuparían más de 500 MB."""
    pixels = np.asarray(gray)
    height, width = (side // cell * cell for side in pixels.shape)
    for top in range(0, height, 32 * cell):
        bottom = min(height, top + 32 * cell)
        yield top, bottom, pixels[:, :width]


def _cells(band: np.ndarray, cell: int) -> np.ndarray:
    """Los puntos de cada celda, en los ejes 1 y 3."""
    return band.reshape(band.shape[0] // cell, cell, band.shape[1] // cell, cell)


def _image(mask: np.ndarray) -> Image.Image:
    return Image.fromarray(np.where(mask, 255, 0).astype(np.uint8))


def _even_paper(gray: Image.Image, cell: int) -> Image.Image:
    """Si la página es papel que no llega a blanco, el papel pasa a blanco en todas partes.

    Es papel si su tono, el más claro de cada celda, cambia despacio de un lado a otro, y si no hay casi nada más claro que él: las
    letras blancas de una diapositiva de color desaparecerían."""
    light = np.concatenate([_cells(px[top:bottom], cell).max(axis=(1, 3)) for top, bottom, px in _bands(gray, cell)])
    if np.median(light) >= 250 or np.percentile(light, 5) < 90:
        return gray
    steps = [np.abs(np.diff(light.astype(np.int16), axis=axis)) for axis in (0, 1)]
    if np.mean(np.concatenate([s.ravel() for s in steps]) <= 8) < 0.85:
        return gray
    # La mediana quita las letras gruesas y las motas; el tono del papel sigue de una celda a otra.
    tone = Image.fromarray(light).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MedianFilter(9)).filter(ImageFilter.GaussianBlur(2))
    paper, pixels = np.asarray(tone.resize(gray.size, Image.Resampling.BILINEAR)), np.asarray(gray)
    even, lighter = np.empty(pixels.shape, np.uint8), 0
    for top in range(0, gray.height, 32 * cell):
        band = slice(top, top + 32 * cell)
        ratio = pixels[band].astype(np.float32) / np.maximum(paper[band], 1)
        lighter += int((ratio > 1.15).sum())
        even[band] = np.minimum(ratio / 0.94 * 255, 255)  # con el grano del papel también en blanco
    return gray if lighter > pixels.size / 1000 else Image.fromarray(even)


def _photos(gray: Image.Image, cell: int) -> Image.Image | None:
    """Dónde hay fotos: zonas grandes de tonos medios que cambian poco a poco y que, vistas de lejos, son unas claras y otras
    oscuras. Un sombreado liso no cambia, y el papel de un escaneo cambia pero es todo del mismo tono."""
    parts = []
    for top, bottom, everything in _bands(gray, cell):
        above = min(top, 1)
        px = everything[top - above:bottom].astype(np.int16)
        step = np.zeros(px.shape, np.int16)
        step[:, 1:] = np.abs(np.diff(px, axis=1))
        step[1:] = np.maximum(step[1:], np.abs(np.diff(px, axis=0)))
        px, step = px[above:], step[above:]
        cells = _cells(px, cell)
        parts.append((_cells((step > 0) & (step <= SOFT_STEP) & (px > 25) & (px < 235), cell).mean(axis=(1, 3)), cells.max(axis=(1, 3)),
                      cells.min(axis=(1, 3)), _cells((px > 25) & (px <= THRESHOLD), cell).mean(axis=(1, 3)) > 0.2))
    soft, light, low, dark = (np.concatenate(values) for values in zip(*parts, strict=True))
    calm = light - low < 90  # sin letras dentro: las blancas sobre un fondo oscuro no son luces de una foto
    # Las partes quemadas o negras de una foto van con ella, y lo que mide menos de tres celdas de lado no es una foto.
    found = _image(soft > 0.35)
    for change in (ImageFilter.MaxFilter(5), ImageFilter.MinFilter(5), ImageFilter.MinFilter(3), ImageFilter.MaxFilter(3)):
        found = found.filter(change)
    keep = np.zeros(soft.shape, bool)
    for area in _areas(np.asarray(found) > 0):
        if area.sum() >= 40 and (area & calm).sum() >= 12 and light[area & calm].std() > 18:
            keep |= area
    if not keep.any():
        return None
    # Las partes lisas y oscuras de al lado son de la misma imagen: con el corte se quedarían negras y con un borde a escalones.
    for _ in range(8):
        keep |= (np.asarray(_image(keep).filter(ImageFilter.MaxFilter(3))) > 0) & dark
    mask = Image.new("L", gray.size, 0)
    mask.paste(_image(keep).resize((keep.shape[1] * cell, keep.shape[0] * cell), Image.Resampling.NEAREST), (0, 0))
    return mask


def _areas(found: np.ndarray):
    """Cada zona unida de `found`, como máscara."""
    canvas = Image.fromarray(found.astype(np.uint8)).copy()  # la de `fromarray` es de solo lectura
    for label in range(2, 255):
        left = np.argwhere(np.asarray(canvas) == 1)
        if not len(left):
            return
        ImageDraw.floodfill(canvas, (int(left[0][1]), int(left[0][0])), label)
        yield np.asarray(canvas) == label
