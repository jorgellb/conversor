"""Un dibujo de colores planos (logotipo, icono, rótulo, plano) separado en sus tintas, para vectorizarlo limpio.

vtracer agrupa píxeles parecidos, así que el borde suavizado de una forma (los píxeles a medio camino entre dos colores)
y el ruido del JPEG le salen como formas propias: halos, dientes, letras rotas y líneas que faltan. Aquí se busca primero
qué colores tiene de verdad el dibujo y se reparte cada píxel intermedio entre los dos que mezcla.
"""
from __future__ import annotations

import numpy as np

MAX_INKS = 24
RADIUS = 48.0  # dos colores a menos de esta distancia (RGB) son la misma tinta


class _Colors:
    """Los colores de unos píxeles agrupados de 4 en 4 por canal, con su media y cuántos píxeles son."""

    def __init__(self, pixels: np.ndarray):
        c = pixels.astype(np.int32) >> 2
        key = (c[:, 0] << 12) | (c[:, 1] << 6) | c[:, 2]
        counts = np.bincount(key, minlength=1 << 18)
        used = np.flatnonzero(counts)
        self.weight = counts[used].astype(float)
        self.mean = np.stack([np.bincount(key, weights=pixels[:, k], minlength=1 << 18)[used] for k in range(3)], axis=1) / self.weight[:, None]


def _mix(colors: np.ndarray, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Distancia de cada color a la mezcla más parecida de `a` y `b`, y cuánto lleva de `b` (0-1)."""
    d = b - a
    t = np.clip(((colors - a) @ d) / np.maximum(1.0, (d * d).sum()), 0, 1)
    return np.linalg.norm(colors - a - t[:, None] * d, axis=1), t


def _unexplained(colors: np.ndarray, inks: list[np.ndarray]) -> np.ndarray:
    best = np.min([np.linalg.norm(colors - c, axis=1) for c in inks], axis=0)
    for i in range(len(inks)):
        for j in range(i):
            best = np.minimum(best, _mix(colors, inks[i], inks[j])[0])
    return best


def flat_mask(rgb: np.ndarray, noise: int) -> np.ndarray:
    """Los píxeles de zona lisa: su entorno de 3×3 apenas cambia."""
    from scipy import ndimage

    hi = ndimage.maximum_filter(rgb, size=(3, 3, 1)).astype(np.int16)
    return (hi - ndimage.minimum_filter(rgb, size=(3, 3, 1))).max(axis=2) <= noise


def _ridges(rgb: np.ndarray, idx: np.ndarray, noise: int) -> np.ndarray:
    """Los colores del eje de los trazos de uno o dos píxeles: a los dos lados hay lo mismo y en medio, otra cosa."""
    h, w = rgb.shape[:2]
    y, x = np.divmod(idx, w)
    inside = (y > 1) & (y < h - 2) & (x > 1) & (x < w - 2)
    y, x = y[inside], x[inside]
    c = rgb[y, x].astype(np.int16)
    found = np.zeros(len(y), bool)
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a, b = rgb[y + 2 * dy, x + 2 * dx].astype(np.int16), rgb[y - 2 * dy, x - 2 * dx].astype(np.int16)
        a1, b1 = rgb[y + dy, x + dx].astype(np.int16), rgb[y - dy, x - dx].astype(np.int16)
        away = np.minimum(np.abs(c - a).max(axis=1), np.abs(c - b).max(axis=1))
        found |= (np.abs(a - b).max(axis=1) <= 16 + noise) & (away > 16 + noise) \
            & (np.abs(c - a).sum(axis=1) >= np.abs(a1 - a).sum(axis=1)) & (np.abs(c - b).sum(axis=1) >= np.abs(b1 - b).sum(axis=1))
    return rgb[y[found], x[found]]


def _purest(colors: np.ndarray, weight: np.ndarray, inks: list[np.ndarray], seed: np.ndarray, noise: int) -> np.ndarray:
    """Lo más lejos que llegan esos colores saliendo de su fondo en la dirección de `seed`: lo más parecido al color puro."""
    best, most = seed, 0.0
    for ink in inks:
        way = seed - ink
        way /= max(1.0, np.linalg.norm(way))
        along = (colors - ink) @ way
        beam = (along > 30) & (np.linalg.norm(colors - ink - along[:, None] * way, axis=1) < along * (0.15 + noise / 150))
        if weight[beam].sum() > most:
            most = weight[beam].sum()
            order = np.flatnonzero(beam)[np.argsort(-along[beam])]
            top = order[: int(np.searchsorted(np.cumsum(weight[order]), most * 0.1)) + 1]
            best = np.average(colors[top], axis=0, weights=weight[top])
    return best


def inks_of(rgb: np.ndarray, mask: np.ndarray, flat: np.ndarray, noise: int) -> np.ndarray | None:
    """Las tintas del dibujo, o None si es una foto o lleva degradados."""
    total, solid = int(mask.sum()), mask & flat
    area = int(solid.sum())
    if not total or area < max(9, total * 0.1):
        return None
    near = 10 + noise / 2
    colors = _Colors(rgb[solid])
    inks: list[np.ndarray] = []
    left, tight = colors.weight.copy(), 0.0
    while left.max() > max(12, total * 0.0004):
        peak = colors.mean[int(left.argmax())]
        dist = np.linalg.norm(colors.mean - peak, axis=1)
        if not inks or min(np.linalg.norm(peak - i) for i in inks) > near * 1.6:
            if len(inks) >= MAX_INKS:
                return None
            tight += left[dist <= 4 + noise / 3].sum()
            core = (dist <= near) & (left > 0)
            inks.append(np.average(colors.mean[core], axis=0, weights=left[core]))
        left[dist <= near] = 0
    # En un dibujo los píxeles lisos se apiñan en unos pocos colores exactos; en una foto o un degradado se reparten.
    if not inks or tight < area * 0.9:
        return None
    # El color exacto: la mediana de sus píxeles, que el ruido del JPEG no mueve (un blanco sigue siendo blanco).
    pixels = rgb[solid].astype(np.float32)
    nearest = np.argmin(np.stack([((pixels - i) ** 2).sum(axis=1) for i in inks]), axis=0)
    inks = [np.median(pixels[nearest == k], axis=0).astype(np.float64) if (nearest == k).any() else i for k, i in enumerate(inks)]
    solids, thin = len(inks), np.flatnonzero((mask & ~flat).ravel())
    if len(thin):
        few = max(24, total * (0.0001 if noise < 10 else 0.0005))
        # Líneas finas de color parejo, como la rejilla gris de un gráfico: ningún píxel suyo es liso.
        lines = _Colors(_ridges(rgb, thin, noise))
        left = lines.weight.copy()
        while len(left) and left.max() > 0 and left.sum() > few and len(inks) < MAX_INKS:
            peak = lines.mean[int(left.argmax())]
            dist = np.linalg.norm(lines.mean - peak, axis=1)
            core, group = (dist <= near) & (left > 0), (dist <= RADIUS) & (left > 0)
            if left[core].sum() > max(few, left[group].sum() * 0.6) and min(np.linalg.norm(peak - i) for i in inks) > 24 + noise:
                inks.append(np.average(lines.mean[core], axis=0, weights=left[core]))
            left[group] = 0
        solids = len(inks)
        # Tintas que solo aparecen en trazos finos suavizados (rótulos pequeños): el color puro no llega a verse, solo su
        # mezcla con el fondo. Se toma el extremo de los colores que las demás no explican.
        colors = _Colors(rgb.reshape(-1, 3)[thin])
        for _ in range(MAX_INKS):  # con tope: una tinta nueva puede quitar otra y volver a hacer falta
            if len(inks) >= MAX_INKS:
                break
            odd = _unexplained(colors.mean, inks) > 24 + 2 * noise
            if colors.weight[odd].sum() < few:
                break
            c, w = colors.mean[odd], colors.weight[odd]
            order = np.argsort(-np.min([np.linalg.norm(c - i, axis=1) for i in inks], axis=0))
            top = order[: int(np.searchsorted(np.cumsum(w[order]), w.sum() * 0.1)) + 1]
            seed = _purest(c, w, inks, np.average(c[top], axis=0, weights=w[top]), noise)
            if min(np.linalg.norm(seed - i) for i in inks) < RADIUS:
                break
            inks.append(seed)
            # La tinta nueva puede explicar una anterior que solo era su mezcla con el fondo.
            inks[solids:] = [i for k, i in enumerate(inks[solids:], solids)
                             if k == len(inks) - 1 or _unexplained(i[None], inks[:k] + inks[k + 1:])[0] > 24 + noise]
        if noise > 10:
            # El JPEG guarda la luz del trazo pero reparte su color con el fondo: el de verdad es el de sus píxeles más vivos.
            nearest = np.argmin(np.stack([((colors.mean - i) ** 2).sum(axis=1) for i in inks]), axis=0)
            vivid = np.linalg.norm(colors.mean - colors.mean.mean(axis=1, keepdims=True), axis=1)
            for k in range(solids, len(inks)):
                order = np.flatnonzero(nearest == k)
                order = order[np.argsort(-vivid[order])]
                if len(order) and vivid[order[0]] > 40:
                    share = np.cumsum(colors.weight[order])
                    top = order[: int(np.searchsorted(share, share[-1] * 0.1)) + 1]
                    inks[k] = np.average(colors.mean[top], axis=0, weights=colors.weight[top])
    return np.rint(np.array(inks)).astype(np.float32)


def separate(rgb: np.ndarray, big: np.ndarray, flat: np.ndarray, inks: np.ndarray, noise: int) -> np.ndarray:
    """Qué tinta lleva cada píxel de `big`, que es `rgb` ampliada un número entero de veces."""
    from scipy import ndimage

    h, w = flat.shape
    scale = big.shape[0] // h
    pixels = rgb.astype(np.float32)
    nearest = np.argmin(np.stack([((pixels - i) ** 2).sum(axis=2) for i in inks]), axis=0).astype(np.int16)

    def grow(values: np.ndarray) -> np.ndarray:
        return values.repeat(scale, axis=-2).repeat(scale, axis=-1)

    # Entre zonas lisas, cada píxel del borde es de una de las que tiene al lado.
    reach = 3 if noise > 10 else 2
    near = np.stack([ndimage.maximum_filter(flat & (nearest == k), size=2 * reach + 1) for k in range(len(inks))])
    if not near.any(axis=0).all() and flat.any():
        idx = ndimage.distance_transform_edt(~flat, return_distances=False, return_indices=True)
        lone = ~near.any(axis=0)
        near[nearest[idx[0], idx[1]][lone], lone] = True
    out = grow(nearest).ravel()
    todo = np.flatnonzero(~grow(flat).ravel())
    if not len(todo):
        return _smooth(out.reshape(big.shape[:2]), len(inks), scale)
    small = (todo // (w * scale)) // scale * w + (todo % (w * scale)) // scale  # su píxel de la imagen sin ampliar
    colors, around = big.reshape(-1, 3)[todo].astype(np.float32), near.reshape(len(inks), -1)[:, small]
    cost, label = np.full(len(todo), np.inf, np.float32), out[todo]
    for i in range(len(inks)):
        for j in range(i + 1):
            idx = np.flatnonzero(around[i] & around[j])
            if len(idx):
                d, t = _mix(colors[idx], inks[i], inks[j])
                better = d < cost[idx]
                cost[idx[better]], label[idx[better]] = d[better], np.where(t[better] >= 0.5, j, i)
    # Lo que las de al lado no explican es un trazo fino de otra tinta. Cuál, lo dice el píxel más distinto del fondo que hay
    # alrededor; y el borde va a media altura entre los dos, así que un trazo que no llega a su color puro no se pierde. Entre
    # dos tintas el color del JPEG se corre más (guarda menos color que luz) y hace falta que se aparte mucho más.
    odd = cost > np.where(around.sum(axis=0) > 1, 20 + 4 * noise, 20 + noise)
    cells = np.unique(small[odd])
    if len(cells):
        padded = np.pad(pixels, ((1, 1), (1, 1), (0, 0)), mode="edge")
        y, x = np.divmod(cells, w)
        window = np.stack([padded[y + dy, x + dx] for dy in range(3) for dx in range(3)])
        cost[odd] = np.inf
        where = np.searchsorted(cells, small)
        for i in range(len(inks)):
            mine = near[i].ravel()[cells]
            idx = np.flatnonzero(odd & around[i])
            if not mine.any() or not len(idx):
                continue
            far = np.linalg.norm(window - inks[i], axis=2).argmax(axis=0)
            peak = window[far, np.arange(len(cells))]
            best, ink, top = np.full(len(cells), np.inf), np.full(len(cells), i), np.ones(len(cells))
            for j in range(len(inks)):
                if j == i:
                    continue
                d, t = _mix(peak, inks[i], inks[j])
                d = d + (1 - t) * np.linalg.norm(inks[j] - inks[i]) / 4
                if noise > 10:  # el JPEG emborrona el color: lo deciden entre todos los píxeles del trozo de trazo
                    d = _around(d, mine, cells, (h, w))
                better = d < best
                best[better], ink[better], top[better] = d[better], j, t[better]
            own = where[idx]
            a, b = inks[i], inks[ink[own]]
            t = np.clip(((colors[idx] - a) * (b - a)).sum(axis=1) / np.maximum(1.0, ((b - a) ** 2).sum(axis=1)), 0, 1)
            d = np.linalg.norm(colors[idx] - a - t[:, None] * (b - a), axis=1)
            better = d < cost[idx]
            cost[idx[better]], label[idx[better]] = d[better], np.where(t >= top[own] / 2, ink[own], i)[better]
    out[todo] = label
    return _smooth(out.reshape(big.shape[:2]), len(inks), scale)


def clean(labels: np.ndarray, smallest: int) -> np.ndarray:
    """Las motas de menos de `smallest` píxeles, del color que tienen alrededor."""
    from scipy import ndimage

    specks = np.zeros(labels.shape, bool)
    for k in np.unique(labels):
        pieces, _ = ndimage.label(labels == k, np.ones((3, 3), bool))
        few = np.bincount(pieces.ravel()) < smallest
        few[0] = False
        specks |= few[pieces]
    if not specks.any() or specks.all():
        return labels
    idx = ndimage.distance_transform_edt(specks, return_distances=False, return_indices=True)
    return labels[idx[0], idx[1]]


def _around(values: np.ndarray, use: np.ndarray, cells: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """La media de `values` (uno por celda) entre las celdas cercanas."""
    from scipy import ndimage

    total, count = np.zeros(shape, np.float32), np.zeros(shape, np.float32)
    total.ravel()[cells[use]], count.ravel()[cells[use]] = values[use], 1
    total, count = ndimage.uniform_filter(total, 9), ndimage.uniform_filter(count, 9)
    return total.ravel()[cells] / np.maximum(count.ravel()[cells], 1e-6)


def _smooth(labels: np.ndarray, count: int, scale: int) -> np.ndarray:
    """Cada píxel, de la tinta que más pesa a su alrededor: quita los dientes de la ampliación sin mover los bordes."""
    from scipy import ndimage

    if scale < 2:
        return labels
    best, out = np.zeros(labels.shape, np.float32), labels.copy()
    for k in range(count):
        weight = ndimage.gaussian_filter((labels == k).astype(np.float32), 0.35 * scale, truncate=3)
        out = np.where(weight > best, k, out)
        best = np.maximum(best, weight)
    return out.astype(np.int16)
