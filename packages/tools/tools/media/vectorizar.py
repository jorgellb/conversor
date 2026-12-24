"""png-a-svg y jpg-a-svg (7.11): vectorizar con vtracer (Rust, MIT) en `workermedia`.

Un dibujo de colores planos se separa antes en sus tintas (`tintas.py`) y se traza ampliado, para que salga con bordes limpios
y sus colores exactos; una foto o un degradado van a vtracer tal cual, como un póster. El SVG mide lo mismo que la imagen.
"""
from __future__ import annotations

import re

import numpy as np

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name, open_image
from tools.media import tintas
from tools.modos import screen
from tools.pdf.common import with_batch_zip

# Lado mayor con el que se traza: más píxeles solo dan más trazados (y archivos enormes) sin ganar forma.
SIDE = {"dibujo": 2600, "blanco_y_negro": 4000}
PHOTO_SIDE = {"alto": 1600, "medio": 1200, "bajo": 1000}
MAX_SCALE = 4
AREA = 4_500_000  # píxeles de la imagen ampliada: con más tarda mucho y no se nota
MANY_SHAPES = 1500
HEAVY = {"alto": 10_000_000, "medio": 3_000_000, "bajo": 1_500_000}  # bytes de un SVG de foto

PHOTO = {
    # filter_speckle (motas que se ignoran, px), color_precision (bits por canal), layer_difference (separación de capas)
    "alto": (2, 8, 8),
    "medio": (4, 6, 16),
    "bajo": (10, 5, 32),
}
SPECKLE = {"alto": (1, 2), "medio": (2, 3)}  # en un dibujo limpio y en uno con ruido de JPEG o de escáner
MODE = {"curvas": "spline", "poligonos": "polygon", "pixeles": "none"}
NOTES = {
    "small": {"es": "{name}: se ha dibujado a partir de una versión de {w}×{h} px; el SVG conserva el tamaño original.",
              "en": "{name}: it was traced from a {w}×{h} px version; the SVG keeps the original size."},
    "photo": {"es": "{name}: es una foto o lleva degradados, así que sale como una ilustración de {n} formas de color, no como una copia fiel.",
              "en": "{name}: it is a photo or has gradients, so it comes out as an illustration made of {n} coloured shapes, not a faithful copy."},
    "many": {"es": "{name}: píxel a píxel han salido {n} formas y el SVG pesa mucho; con curvas o polígonos pesa bastante menos.",
             "en": "{name}: pixel by pixel it took {n} shapes and the SVG is heavy; with curves or polygons it is much lighter."},
    "white": {"es": "{name}: el dibujo es claro sobre fondo transparente; en blanco y negro sale su silueta en negro.",
              "en": "{name}: the drawing is light on a transparent background; in black and white you get its outline shape in black."},
    "empty": {"es": "{name}: no hay nada que dibujar, la imagen es de un solo tono.",
              "en": "{name}: there is nothing to draw, the image is a single tone."},
}


def _resized(array: np.ndarray, size: tuple[int, int], smooth: bool = True) -> np.ndarray:
    from PIL import Image

    if (array.shape[1], array.shape[0]) == size:
        return array
    return np.asarray(Image.fromarray(array).resize(size, Image.Resampling.BICUBIC if smooth else Image.Resampling.NEAREST))


class _Tracer:
    """Las formas de una imagen ampliada `scale` veces y con un marco transparente de `pad` píxeles."""

    def __init__(self, options, scale: int, pad: int):
        self.options, self.scale, self.pad, self.shapes = options, scale, pad, []

    def trace(self, rgb: np.ndarray, mask: np.ndarray | None, opacity: float = 1.0, **config) -> None:
        import vtracer

        if mask is not None and not mask.any():
            return
        rgba = np.dstack([rgb.astype(np.uint8), np.full(rgb.shape[:2], 255, np.uint8) if mask is None else np.where(mask, 255, 0).astype(np.uint8)])
        if self.pad:
            # vtracer solo respeta la transparencia si es mucha en los bordes: sin el marco, unas esquinas transparentes salen negras.
            rgba = np.pad(rgba, ((self.pad, self.pad), (self.pad, self.pad), (0, 0)))
        settings = {"clustering": "color", "hierarchical": "stacked", "mode": MODE[self.options.trazado], "corner_threshold": 60,
                    "length_threshold": 4.0, "max_iterations": 10, "splice_threshold": 45, "path_precision": 1 if self.scale > 1 else 2, **config}
        try:
            svg = vtracer.Config(**settings).convert_pixels(rgba.tobytes(), rgba.shape[1], rgba.shape[0])
        except BaseException as exc:
            # Un pánico de Rust (PanicException) no hereda de Exception y se llevaría por delante la tarea entera.
            if not isinstance(exc, Exception) and type(exc).__name__ != "PanicException":
                raise
            raise ToolError(ErrorCode.ENGINE_FAILED, "vtracer") from exc
        paths = re.findall(r"<path\b[^>]*/>", svg)
        if opacity < 0.98 and paths:
            paths = [f'<g opacity="{opacity:.2f}">', *paths, "</g>"]
        self.shapes += paths

    def flat(self, rgb: np.ndarray, mask: np.ndarray | None, speckle: int, opacity: float = 1.0) -> None:
        """Colores ya exactos: ni agrupar ni redondear, y las líneas de un píxel en diagonal, enteras (`layer_difference=0`)."""
        self.trace(rgb, mask, opacity, filter_speckle=speckle * self.scale, color_precision=8, layer_difference=0,
                   simplify=1.0 if self.scale > 1 else 0.5)


def _speckle(detail: str, noisy: bool, side: int) -> int:
    """Lado de las motas que se quitan. En «bajo», según el tamaño: 10 píxeles son una mota en un escaneo y una letra en un logotipo pequeño."""
    return max(2, min(10, side // 300)) if detail == "bajo" else SPECKLE[detail][noisy]


def _noise(rgb: np.ndarray, jpg: bool) -> int:
    """Cuánto cambia el color en una zona lisa: mucho en un JPEG, también si alguien lo ha guardado luego como PNG."""
    from scipy import ndimage

    if jpg:
        return 18
    change = (ndimage.maximum_filter(rgb, size=(3, 3, 1)).astype(np.int16) - ndimage.minimum_filter(rgb, size=(3, 3, 1))).max(axis=2)
    return 18 if ((change > 4) & (change <= 18)).sum() > 0.4 * (change > 18).sum() else 6


def _spread(rgb: np.ndarray, good: np.ndarray) -> np.ndarray:
    """El color de los píxeles buenos llevado a los que tienen al lado: el de un píxel transparente no significa nada."""
    from scipy import ndimage

    if good.all() or not good.any():
        return rgb
    idx = ndimage.distance_transform_edt(~good, return_distances=False, return_indices=True)
    return rgb[idx[0], idx[1]]


def _scale(size: tuple[int, int], limit: int, most: int = MAX_SCALE) -> int:
    side = max(size)
    return max(1, min(most if side >= 200 else 2 * most, limit // side, int((AREA / (size[0] * size[1])) ** 0.5)))


def _pixels(rgba: np.ndarray, o, whole: bool) -> tuple[_Tracer, str | None]:
    """«Píxeles»: cada píxel con su color, sin suavizar. En un dibujo de pocos colores (pixel art) no se quita ni uno."""
    few = whole and len(np.unique(rgba[..., :3][rgba[..., 3] >= 128], axis=0)) <= 256
    clear = bool((rgba[..., 3] < 128).any())
    tracer = _Tracer(o, 1, int(clear))
    speckle, precision, difference = (0, 8, 0) if few else PHOTO[o.detalle]
    if o.colores == "blanco_y_negro":
        rgb, mask, note = _ink(rgba, 1)
        tracer.pad = 1
        tracer.trace(rgb, mask, filter_speckle=0 if few else speckle, color_precision=8, layer_difference=0)
        return tracer, note
    tracer.trace(rgba[..., :3], rgba[..., 3] >= 128 if clear else None, filter_speckle=speckle, color_precision=precision, layer_difference=difference)
    return tracer, "many"


def _shadow(tracer: _Tracer, rgb: np.ndarray, alpha: np.ndarray) -> None:
    """Una sombra o un resplandor (transparencia gradual) en capas apiladas que juntas dan la opacidad de cada punto. Son
    formas borrosas: basta con trazarlas sin ampliar."""
    pad, layers = tracer.pad, _Tracer(tracer.options, 1, tracer.pad)
    limits = [10, 26, 45, 66, 90, 118, 150, 185]
    before = 0.0
    for low, high in zip(limits, [*limits[1:], 200]):
        band = (alpha >= low) & (alpha < high)
        if not band.any():
            continue
        target = float(alpha[band].mean()) / 255
        opacity = 1 - (1 - target) / (1 - before)
        layers.flat(np.broadcast_to(rgb[band].mean(axis=0), (*alpha.shape, 3)), alpha >= low, 4, max(0.01, opacity))
        before = target
    if layers.shapes:
        shift = pad - pad * tracer.scale
        tracer.shapes += [f'<g transform="translate({shift} {shift}) scale({tracer.scale})">', *layers.shapes, "</g>"]


def _colour(rgba: np.ndarray, o, jpg: bool) -> tuple[_Tracer, str | None, tuple[int, int]]:
    from PIL import Image
    from scipy import ndimage

    alpha, rgb = rgba[..., 3], rgba[..., :3]
    clear = bool((alpha < 250).any())
    noise = _noise(rgb, jpg or False) if not clear else 6
    # La transparencia también tiene sus niveles: lo opaco, lo que no está y, a veces, partes translúcidas de un nivel fijo.
    levels, soft = np.array([[255.0] * 3], np.float32), False
    solid = np.ones(alpha.shape, bool)
    if clear:
        # Los niveles, en lo que queda a más de dos píxeles de un borde: el propio borde es translúcido por el suavizado.
        as_rgb = np.repeat(alpha[..., None], 3, axis=2)
        still = tintas.flat_mask(as_rgb, 6)
        deep = ndimage.binary_erosion((alpha > 8) & (alpha < 250), np.ones((3, 3), bool), iterations=2)
        if deep.sum() > max(9, alpha.size * 0.0002):
            found = tintas.inks_of(as_rgb, deep, deep, 6)
            soft = found is None
            levels = levels if soft else np.concatenate([levels, found])
        levels = np.concatenate([levels, np.zeros((1, 3), np.float32)])
        solid = alpha >= 250 if soft else (alpha >= 100) | (still & (alpha > 8))
        solid = solid if solid.any() else alpha > 0
        rgb = _spread(rgb, solid)
    flat = tintas.flat_mask(rgb, noise)
    exact = np.unique(rgb[solid], axis=0) if max(alpha.shape) <= 128 else []
    few = 0 < len(exact) <= tintas.MAX_INKS
    if few:  # pixel art: cada píxel ya lleva su color y no hay bordes suavizados que repartir
        flat, inks = np.ones(alpha.shape, bool), exact.astype(np.float32)
    else:
        inks = tintas.inks_of(rgb, solid, flat, noise)
    limit, note, calm = SIDE["dibujo"], None, True
    if inks is None:
        note = "photo"
        calm = clear or tintas.flat_mask(rgb, 6).mean() > 0.8  # un logotipo con degradado: pocas formas y bordes que cuidar
        limit = PHOTO_SIDE["alto"] if calm else PHOTO_SIDE[o.detalle]
        if max(alpha.shape) > limit:
            size = _fit(alpha.shape, limit)
            rgb = np.asarray(Image.fromarray(rgb).resize(size, Image.Resampling.LANCZOS))
            alpha = np.asarray(Image.fromarray(alpha).resize(size, Image.Resampling.LANCZOS))
    scale = _scale(alpha.shape, limit, MAX_SCALE if inks is not None else 2 if calm else 1)
    size = (alpha.shape[1] * scale, alpha.shape[0] * scale)
    tracer = _Tracer(o, scale, int(clear))
    big, big_alpha = _resized(rgb, size), _resized(alpha, size)
    if soft:
        _shadow(tracer, rgba[..., :3] if rgba.shape[:2] == alpha.shape else rgb, alpha)
        regions = [(big_alpha >= 200, 1.0)]
    elif clear:
        as_rgb = np.repeat(alpha[..., None], 3, axis=2)
        which = tintas.separate(as_rgb, np.repeat(big_alpha[..., None], 3, axis=2), tintas.flat_mask(as_rgb, 6), levels, 6)
        regions = [(which == k, float(level[0]) / 255) for k, level in enumerate(levels) if level[0] > 8]
    else:
        regions = [(None, 1.0)]
    if inks is not None:
        # Las motas se quitan aquí y no en vtracer, que al absorberlas mezcla los colores: cada tinta de cada zona, por su lado.
        which = tintas.separate(rgb, big, flat, inks, noise).astype(np.int16)
        for k, (mask, _) in enumerate(regions):
            if mask is not None:
                which[mask] += (k + 1) * len(inks)
        if not few:
            which = tintas.clean(which, (_speckle(o.detalle, noise > 10, max(alpha.shape)) * scale) ** 2)
        colors = inks[which % len(inks)].astype(np.uint8)
        for k, (mask, opacity) in enumerate(regions):
            tracer.flat(colors, None if mask is None else which // len(inks) == k + 1, 0, opacity)
        return tracer, note, (alpha.shape[1], alpha.shape[0])
    speckle, precision, difference = PHOTO[o.detalle]
    before = list(tracer.shapes)
    for _ in range(2):  # una foto con mucha textura da un SVG que ni se abre: se repite con menos matices
        tracer.shapes = list(before)
        for mask, opacity in regions:
            tracer.trace(big, mask, opacity, filter_speckle=speckle * scale, color_precision=precision, layer_difference=difference)
        if sum(map(len, tracer.shapes)) <= HEAVY[o.detalle]:
            break
        speckle, difference = speckle * 2, difference * 2
    # Agrupando colores, el blanco del papel sale como #FDFDFD: un rectángulo que se ve sobre una página blanca.
    tracer.shapes = [re.sub(r'fill="#F[A-F]F[A-F]F[A-F]"', 'fill="#FFFFFF"', s) for s in tracer.shapes]
    return tracer, note, (alpha.shape[1], alpha.shape[0])


def _fit(shape: tuple[int, int], side: int) -> tuple[int, int]:
    h, w = shape
    return max(1, round(w * side / max(h, w))), max(1, round(h * side / max(h, w)))


def _paper(gray: np.ndarray) -> np.ndarray | None:
    """La luz del papel en cada punto si cambia poco a poco (la sombra de una foto o de un escaneo), o None si es parejo."""
    from scipy import ndimage

    h, w = gray.shape
    cell = max(8, max(h, w) // 24)
    rows, cols = -(-h // cell), -(-w // cell)
    if rows < 3 or cols < 3:
        return None
    full = np.pad(gray, ((0, rows * cell - h), (0, cols * cell - w)), mode="edge")
    light = np.percentile(full.reshape(rows, cell, cols, cell).swapaxes(1, 2).reshape(rows, cols, -1), 85, axis=2)
    # Un bloque lleno de tinta no dice nada del papel: vale lo de alrededor.
    light = np.maximum(light, ndimage.median_filter(light, size=3))
    jumps = np.concatenate([np.abs(np.diff(light, axis=0)).ravel(), np.abs(np.diff(light, axis=1)).ravel()])
    low, high = np.percentile(light, [3, 97])
    if high - low < 25 or np.percentile(jumps, 97) > (high - low) * 0.45 or low < 30:
        return None
    # Al centro de cada celda y de ahí, interpolado, a cada píxel.
    y = np.clip((np.arange(h) + 0.5) / cell - 0.5, 0, rows - 1)
    x = np.clip((np.arange(w) + 0.5) / cell - 0.5, 0, cols - 1)
    return ndimage.map_coordinates(ndimage.gaussian_filter(light, 0.7), np.meshgrid(y, x, indexing="ij"), order=1)


def _threshold(gray: np.ndarray) -> float:
    """El gris que separa la tinta del papel (Otsu), a mitad de camino entre los dos: un lápiz flojo también es tinta."""
    counts = np.bincount(np.clip(gray, 0, 255).astype(np.uint8).ravel(), minlength=256).astype(float)
    levels = np.arange(256)
    below, total = np.cumsum(counts), counts.sum()
    mass = np.cumsum(counts * levels)
    with np.errstate(divide="ignore", invalid="ignore"):
        dark, light = mass / below, (mass[-1] - mass) / (total - below)
        between = np.nan_to_num(below * (total - below) * (light - dark) ** 2)
    cut = int(between.argmax())
    if not between[cut] or light[cut] - dark[cut] < 12:  # un solo tono
        return 128.0
    return float(dark[cut] * 0.45 + light[cut] * 0.55)


def _ink(rgba: np.ndarray, scale: int) -> tuple[np.ndarray, np.ndarray, str | None]:
    """Blanco y negro: dónde hay tinta. Lo transparente cuenta como papel blanco."""
    from scipy import ndimage

    alpha = rgba[..., 3].astype(np.float32) / 255
    luma = rgba[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)
    gray, note = luma * alpha + 255 * (1 - alpha), None
    size = (rgba.shape[1] * scale, rgba.shape[0] * scale)
    opaque = rgba[..., 3] >= 128
    if (~opaque).any() and opaque.any() and (gray[opaque] < min(200.0, _threshold(gray))).mean() < 0.02:
        gray, note = 255 * (1 - alpha), "white"
    elif (paper := _paper(gray)) is not None:
        gray = np.clip(gray / np.maximum(paper, 1) * 255, 0, 255)
    cut = _threshold(gray)
    big = _resized(np.rint(gray).astype(np.uint8), size)
    mask = (big if scale < 2 else ndimage.gaussian_filter(big.astype(np.float32), 0.35 * scale, truncate=3)) < cut
    return np.zeros((*mask.shape, 3), np.uint8), mask, note if mask.any() else "empty"


def _black(rgba: np.ndarray, o, jpg: bool) -> tuple[_Tracer, str | None]:
    scale = _scale(rgba.shape[:2], SIDE["blanco_y_negro"])
    noisy = jpg or _noise(rgba[..., :3], False) > 10
    rgb, mask, note = _ink(rgba, scale)
    tracer = _Tracer(o, scale, 1)
    if mask.any():
        tracer.flat(rgb, mask, _speckle(o.detalle, noisy, max(rgba.shape)))
    return tracer, note


def _draw(img, o, jpg: bool) -> tuple[str, list[tuple[str, dict]]]:
    """El SVG de una imagen y sus avisos (clave de NOTES y sus datos)."""
    from PIL import Image

    width, height = img.size
    limit = SIDE["blanco_y_negro"] if o.colores == "blanco_y_negro" else SIDE["dibujo"]
    if o.trazado == "pixeles":
        limit = PHOTO_SIDE["alto"]
    if max(img.size) > limit:
        img = img.resize(_fit((height, width), limit), Image.Resampling.LANCZOS)
    rgba = np.asarray(img)
    used = img.size
    if o.trazado == "pixeles":
        tracer, note = _pixels(rgba, o, used == (width, height))
    elif o.colores == "blanco_y_negro":
        tracer, note = _black(rgba, o, jpg)
    else:
        tracer, note, used = _colour(rgba, o, jpg)
    notes: list[tuple[str, dict]] = []
    if used != (width, height):
        notes.append(("small", {"w": used[0], "h": used[1]}))
    count = sum(s.startswith("<path") for s in tracer.shapes)
    if not count:
        note = "empty"
    if note and (note not in ("photo", "many") or count > MANY_SHAPES):
        notes.append((note, {"n": count}))
    pad = tracer.pad
    svg = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{width}" height="{height}" '
           f'viewBox="{pad} {pad} {used[0] * tracer.scale} {used[1] * tracer.scale}">\n' + "\n".join(tracer.shapes) + "\n</svg>\n")
    return svg, notes


def run(ctx: ToolContext) -> list[dict]:
    from PIL import ImageOps

    outputs, notes = [], []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        with open_image(inp.path, ctx.settings.IMAGE_MAX_PIXELS) as img:
            img = screen(ImageOps.exif_transpose(img), ctx.settings.CMYK_ICC_PROFILE).convert("RGBA")
            svg, said = _draw(img, ctx.options, ctx.tool == "jpg-a-svg")
        notes += [NOTES[key].get(ctx.locale, NOTES[key]["es"]).format(name=inp.name, **data) for key, data in said]
        name = derived_name(inp.name, "", "svg")
        dst = ctx.output(name)
        dst.write_text(svg, encoding="utf-8")
        outputs.append({"path": str(dst), "name": name})
    if notes and outputs:
        outputs[0]["note"] = " ".join(notes)
    return with_batch_zip(ctx, outputs, "imagenes-svg.zip")
