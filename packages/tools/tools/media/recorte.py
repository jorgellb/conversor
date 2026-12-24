"""Del «esto es la figura» del modelo a un recorte con el borde de verdad (quitar-fondo).

U²-Net contesta con una máscara de 320 × 320 puntos: en una foto de 12 megapíxeles, cada punto son 12 de la foto. Con
ella se sabe dónde está la figura, no por dónde va su borde. Aquí se decide el borde mirando los colores de la foto
(matización de forma cerrada, de Levin, Lischinski y Weiss), se quita del pelo el color de lo que había detrás y se
aplica a la foto entera por franjas, para que una foto de 100 megapíxeles quepa en la memoria del worker. Solo con numpy y
scipy: pymatting necesita numba, que ocupa cientos de megas y compila al arrancar.
"""
from __future__ import annotations

import numpy as np

LOOK_PIXELS = 1_000_000  # para el modelo basta: él la reduce a 320 × 320
WORK_PIXELS = 900_000  # tamaño al que se decide el borde
# Con la figura pequeña, el modelo mira otra vez solo su zona. Si ya ocupa buena parte de la foto, la segunda vista le
# quita el entorno y acierta menos (perdía una pata de un tigre y la balda de unas macetas).
SMALL_FIGURE = 0.36
SAME_FIGURE = 0.8
INSIDE, OUTSIDE = 1.5, 2.5  # ancho de la franja dudosa a cada lado del borde, en puntos del modelo
SURE = 0.9  # figura por encima, fondo por debajo de 1 − SURE
TRUST = 0.03  # peso de lo que dice el modelo donde los colores no deciden (un neumático negro sobre su sombra)
HAZE = 0.04  # opacidad que es ruido: por debajo es fondo y por encima de 1 − HAZE es figura
EPSILON = 1e-5
WINDOWS = 20_000
STRIP_PIXELS = 1_500_000


def _reduced(img, pixels: int, box=None):
    """`img`, o solo ese trozo, con un máximo de puntos."""
    from PIL import Image

    x0, y0, x1, y1 = box or (0, 0, *img.size)
    w, h = x1 - x0, y1 - y0
    k = min(1.0, (pixels / (w * h)) ** 0.5)
    if k == 1:
        return img.crop(box) if box else img
    return img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS, box=box, reducing_gap=3.0)


def _resized(plane: np.ndarray, size: tuple[int, int], box=None, nearest: bool = False) -> np.ndarray:
    """Un plano (o varios) de decimales a otro tamaño; con `box`, solo ese trozo."""
    from PIL import Image

    how = Image.NEAREST if nearest else Image.BILINEAR
    if plane.ndim == 3:
        return np.dstack([_resized(plane[..., c], size, box) for c in range(plane.shape[2])])
    return np.asarray(Image.fromarray(plane.astype(np.float32)).resize(size, how, box=box))


def _ask(model, img) -> np.ndarray:
    """La máscara del modelo, de 0 a 1, al tamaño de `img`."""
    return np.clip(_resized(model(img), img.size), 0, 1)


def _around(mask: np.ndarray, level: float, margin: float) -> tuple[float, float, float, float] | None:
    """La caja de la figura, en fracciones del lado, con un margen."""
    rows, cols = np.flatnonzero((mask > level).any(1)), np.flatnonzero((mask > level).any(0))
    if not len(rows):
        return None
    h, w = mask.shape
    x0, x1, y0, y1 = cols[0], cols[-1] + 1, rows[0], rows[-1] + 1
    dx, dy = (x1 - x0) * margin + w / 100, (y1 - y0) * margin + h / 100
    return max(0.0, (x0 - dx) / w), max(0.0, (y0 - dy) / h), min(1.0, (x1 + dx) / w), min(1.0, (y1 + dy) / h)


def _pixels(box, size) -> tuple[int, int, int, int]:
    w, h = size
    x0, y0 = int(box[0] * w), int(box[1] * h)
    return x0, y0, max(x0 + 1, min(w, round(box[2] * w))), max(y0 + 1, min(h, round(box[3] * h)))


def find(model, img) -> tuple[np.ndarray, float]:
    """La máscara del modelo sobre una copia pequeña, y cuánto mide en la foto (en fracción del lado) lo que ha mirado."""
    look = _reduced(img, LOOK_PIXELS)
    mask = _ask(model, look)
    box = _around(mask, 0.5, 0.12)
    if box is None or (box[2] - box[0]) * (box[3] - box[1]) > SMALL_FIGURE:
        return mask, 1.0
    x0, y0, x1, y1 = _pixels(box, look.size)
    big = _pixels((x0 / look.width, y0 / look.height, x1 / look.width, y1 / look.height), img.size)
    closer = _ask(model, _reduced(img, LOOK_PIXELS, big))
    second = np.zeros_like(mask)
    second[y0:y1, x0:x1] = _resized(closer, (x1 - x0, y1 - y0))
    a, b = mask > 0.5, second > 0.5
    if np.count_nonzero(a & b) < SAME_FIGURE * np.count_nonzero(a | b):
        return mask, 1.0  # ha visto otra cosa: manda la foto entera
    return second, max((x1 - x0) / look.width, (y1 - y0) / look.height)


def _trimap(mask: np.ndarray, cell: float) -> np.ndarray:
    """1 donde es figura seguro, 0 donde es fondo seguro y 0,5 en la franja del borde, de unos puntos del modelo."""
    from scipy import ndimage

    figure = ndimage.binary_erosion(mask > SURE, iterations=max(1, round(cell * INSIDE)), border_value=1)
    ground = ndimage.binary_erosion(mask < 1 - SURE, iterations=max(1, round(cell * OUTSIDE)), border_value=1)
    out = np.full(mask.shape, 0.5, np.float32)
    out[figure], out[ground] = 1, 0
    return out


def _bonds(rgb: np.ndarray, trimap: np.ndarray):
    """Lo que atan entre sí los puntos dudosos (la matriz de la matización de Levin en ventanas de 3 × 3) y lo que tiran
    de ellos los ya decididos. Solo se monta para la franja del borde: para la foto entera no cabría."""
    from scipy import ndimage, sparse

    h, w = trimap.shape
    unsure = trimap == 0.5
    count = int(np.count_nonzero(unsure))
    order = np.full(h * w, -1, np.int32)
    order[unsure.ravel()] = np.arange(count, dtype=np.int32)
    centres = ndimage.binary_dilation(unsure, np.ones((3, 3), bool))
    centres[[0, -1]] = centres[:, [0, -1]] = False
    centres = np.flatnonzero(centres)
    near = np.array([dy * w + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)])
    dots, values = rgb.reshape(-1, 3), trimap.ravel()
    matrix, pull = sparse.csr_matrix((count, count)), np.zeros(count)
    for start in range(0, len(centres), WINDOWS):
        window = centres[start:start + WINDOWS, None] + near
        c = dots[window].astype(np.float64)
        c -= c.mean(1, keepdims=True)
        cov = (np.einsum("nki,nkj->nij", c, c) + EPSILON * np.eye(3)) / 9
        tie = np.eye(9) - (1 + np.einsum("nki,nij,nlj->nkl", c, np.linalg.inv(cov), c, optimize=True)) / 9
        rows, cols = np.broadcast_to(order[window][:, :, None], tie.shape), np.broadcast_to(order[window][:, None, :], tie.shape)
        loose = (rows >= 0) & (cols >= 0)
        matrix = matrix + sparse.csr_matrix((tie[loose], (rows[loose], cols[loose])), (count, count))
        fixed = (rows >= 0) & (cols < 0)
        given = np.broadcast_to(values[window][:, None, :], tie.shape)
        pull -= np.bincount(rows[fixed], tie[fixed] * given[fixed], count)
    return matrix, pull


def _matting(rgb: np.ndarray, trimap: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """La opacidad que explica los colores de la franja, con la del modelo como opinión previa."""
    from scipy import sparse
    from scipy.sparse.linalg import LinearOperator, cg

    unsure = trimap == 0.5
    matrix, pull = _bonds(rgb, trimap)
    before = np.clip((mask[unsure] - 0.5) * 1.6 + 0.5, 0, 1).astype(np.float64)
    system = (matrix + TRUST * sparse.identity(matrix.shape[0])).tocsr()
    scale = 1 / system.diagonal()
    solved, _ = cg(system, pull + TRUST * before, x0=before, rtol=1e-4, maxiter=500,
                   M=LinearOperator(system.shape, lambda x: scale * x.ravel(), dtype=np.float64))
    out = trimap.copy()
    out[unsure] = np.clip(solved, 0, 1)
    return out


def _own_colour(rgb: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """El color de la figura sin lo que se ve a través de ella (Forte, «Approximate Fast Foreground Colour Estimation»):
    de lejos para saber qué hay a cada lado y de cerca para el detalle."""
    from scipy import ndimage

    def blur(x, r):
        return ndimage.uniform_filter(x, size=(2 * r + 1, 2 * r + 1) + (1,) * (x.ndim - 2), mode="nearest")

    a = alpha[..., None]
    figure, ground = rgb, rgb
    for r in (45, 6):
        near, far = blur(alpha, r)[..., None], blur(1 - alpha, r)[..., None]
        figure = blur(figure * a, r) / (near + 1e-5)
        ground = blur(ground * (1 - a), r) / (far + 1e-5)
        figure = np.clip(figure + a * (rgb - a * figure - (1 - a) * ground), 0, 1)
    return figure.astype(np.float32)


def _follow(rgb: np.ndarray, alpha: np.ndarray, r: int = 2, eps: float = 1e-5) -> tuple[np.ndarray, np.ndarray]:
    """Filtro guiado (He, Sun y Tang): `alpha` ≈ a · color + b en cada vecindad. Los coeficientes se amplían sin perder el
    detalle de la foto grande, cosa que no pasa con la propia máscara."""
    from scipy import ndimage

    def mean(x):
        return ndimage.uniform_filter(x, size=(2 * r + 1, 2 * r + 1) + (1,) * (x.ndim - 2), mode="reflect")

    m, p = mean(rgb), mean(alpha)
    cov = mean(rgb * alpha[..., None]) - m * p[..., None]
    var = np.empty((*alpha.shape, 3, 3), np.float32)
    for i in range(3):
        for j in range(i, 3):
            var[..., i, j] = var[..., j, i] = mean(rgb[..., i] * rgb[..., j]) - m[..., i] * m[..., j] + (eps if i == j else 0)
    a = np.linalg.solve(var, cov[..., None])[..., 0]
    return mean(a), mean(p - (a * m).sum(-1))


def _firm(alpha: np.ndarray) -> np.ndarray:
    return np.clip((alpha - HAZE) / (1 - 2 * HAZE), 0, 1)


def _border(alpha: np.ndarray, corner: tuple[int, int], size: tuple[int, int], whole: tuple[int, int]) -> tuple[int, int, int, int]:
    """La caja de lo que se ve, en puntos de la foto, con un margen del 2 % (`corner` y `size`, los del trozo de `alpha`)."""
    box = _around(alpha, 0.03, 0)
    x0, y0, x1, y1 = _pixels(box, size) if box else (0, 0, *size)
    x0, y0, x1, y1 = x0 + corner[0], y0 + corner[1], x1 + corner[0], y1 + corner[1]
    pad = max(2, round(max(x1 - x0, y1 - y0) * 0.02))
    return max(0, x0 - pad), max(0, y0 - pad), min(whole[0], x1 + pad), min(whole[1], y1 + pad)


def cut_out(model, img, fine: bool = True, back: tuple[int, int, int] | None = None, crop: bool = False, clear=None):
    """`img` (RGB) sin su fondo: en RGBA, o en RGB sobre el color `back`.

    Con `fine`, el borde se decide por los colores de la foto; sin él, por la máscara del modelo suavizada. `crop` ajusta
    el resultado a la figura. `clear` es la transparencia que ya traía la imagen.
    """
    from PIL import Image

    look, looked = find(model, img)
    empty = (0, 0, 0, 0) if back is None else back
    mode = "RGBA" if back is None else "RGB"
    where = _around(look, 1 - SURE, 0.02)
    if where is None:
        return Image.new(mode, img.size, empty)
    left, top, right, bottom = _pixels(where, img.size)
    size = (right - left, bottom - top)
    small = _reduced(img, WORK_PIXELS, (left, top, right, bottom))
    rgb = np.asarray(small, np.float32) / 255
    mask = _resized(look, small.size, box=(left * look.shape[1] / img.width, top * look.shape[0] / img.height,
                                           right * look.shape[1] / img.width, bottom * look.shape[0] / img.height))
    cell = looked * max(img.size) / model.side * small.width / size[0]  # lo que mide aquí un punto del modelo
    trimap = _trimap(mask, cell)
    if fine and (trimap == 0.5).any():
        alpha = _matting(rgb, trimap, mask)
    else:
        alpha = np.clip((mask - 0.5) * 2 + 0.5, 0, 1)
    shift = _own_colour(rgb, alpha) - rgb
    whole = small.size == size
    slope, base = _follow(rgb, alpha) if fine and not whole else (None, None)
    frame = _border(_firm(alpha), (left, top), size, img.size) if crop else (0, 0, *img.size)
    out = Image.new(mode, (frame[2] - frame[0], frame[3] - frame[1]), empty)
    rows = max(16, STRIP_PIXELS // size[0])
    for y in range(0, size[1], rows):
        end = min(size[1], y + rows)
        strip, box = (size[0], end - y), (0, y * small.height / size[1], small.width, end * small.height / size[1])
        place = (left, top + y, right, top + end)
        dots = np.asarray(img.crop(place), np.float32) / 255
        if slope is None:
            a = _resized(alpha, strip, box)
        else:
            a = (_resized(slope, strip, box) * dots).sum(-1) + _resized(base, strip, box)
        a = _firm(a)
        a[a < 1 / 255] = 0
        if fine:
            known = _resized(trimap, strip, box, nearest=True)
            a = np.where(known == 0.5, a, known)
        c = np.where((a >= 1)[..., None], dots, np.clip(dots + _resized(shift, strip, box), 0, 1))
        if clear is not None:
            a = a * (np.asarray(clear.crop(place), np.float32) / 255)
        if back is None:
            c = np.dstack([np.where((a > 0)[..., None], c, 0), a])  # sin restos del fondo bajo la transparencia
        else:
            c = c * a[..., None] + np.array(back, np.float32) / 255 * (1 - a[..., None])
        out.paste(Image.fromarray((c * 255 + 0.5).astype(np.uint8), mode), (left - frame[0], top + y - frame[1]))
    return out
