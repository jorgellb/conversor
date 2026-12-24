"""Polígonos de más de tres lados a triángulos, y limpieza de lo que dejan los programas de 3D al exportar.

Un OBJ, un PLY, un OFF, un VRML, un X3D o un USD pueden traer caras de cualquier número de lados, también cóncavas (la «L»
de una escuadra modelada en Blender). El abanico desde el primer vértice solo vale si todos sus triángulos miran al mismo
lado: con una cara cóncava tapa el hueco y la pieza sale con más superficie de la que tiene. Las que no valen se recortan
por orejas. Solo numpy: lo usa también la imagen de CAD.
"""
from __future__ import annotations

import numpy as np

MAX_EAR_VERTICES = 5_000  # el recorte por orejas crece con el cuadrado de los vértices del polígono
MAX_EAR_TOTAL = 2_000_000


def triangulate(vertices: np.ndarray, indices: np.ndarray, counts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(triángulos, polígono de cada uno). `indices` son los vértices de todos los polígonos seguidos y `counts`, cuántos
    tiene cada uno; los de menos de 3 no dan triángulos."""
    indices, counts = np.asarray(indices, dtype=np.int64), np.asarray(counts, dtype=np.int64)
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]]) if len(counts) else np.zeros(0, dtype=np.int64)
    tri_counts = np.maximum(counts - 2, 0)
    total = int(tri_counts.sum())
    if not total:
        return np.zeros((0, 3), dtype=np.int64), np.zeros(0, dtype=np.int64)
    poly = np.repeat(np.arange(len(counts)), tri_counts)
    # El k-ésimo triángulo de cada polígono usa los vértices 0, k y k+1 (D-256).
    first = np.concatenate([[0], np.cumsum(tri_counts)[:-1]])
    k = np.arange(total) - first[poly] + 1
    base = starts[poly]
    faces = np.c_[indices[base], indices[base + k], indices[base + k + 1]]
    if (counts > 3).any() and faces.min() >= 0 and faces.max() < len(vertices):
        _fix_concave(vertices, indices, counts, starts, first, faces, poly)
    return faces, poly


def _fix_concave(vertices, indices, counts, starts, first, faces, poly) -> None:
    """Cambia, en `faces`, los triángulos de los polígonos cuyo abanico no vale."""
    many = np.flatnonzero(counts[poly] > 3)
    tri = vertices[faces[many]]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    owner = poly[many]
    normal = np.stack([np.bincount(owner, weights=cross[:, c], minlength=len(counts)) for c in range(3)], axis=1)
    side = np.einsum("ij,ij->i", cross, normal[owner])
    size = np.einsum("ij,ij->i", normal, normal)[owner]
    bad = np.unique(owner[side < -1e-9 * size])
    work = 0
    for p in bad.tolist():
        n = int(counts[p])
        work += n
        if n > MAX_EAR_VERTICES or work > MAX_EAR_TOTAL:
            continue
        loop = indices[starts[p]:starts[p] + n]
        ears = _ears(vertices[loop], normal[p])
        faces[first[p]:first[p] + n - 2] = loop[ears]


def _ears(points: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Los n−2 triángulos de un polígono simple, visto a lo largo de su normal y quitándole orejas."""
    drop = int(np.argmax(np.abs(normal)))
    u, v = ((1, 2), (2, 0), (0, 1))[drop]
    flat = points[:, [u, v]] if normal[drop] > 0 else points[:, [v, u]]  # antihorario
    x, y = flat[:, 0].tolist(), flat[:, 1].tolist()
    ring = list(range(len(points)))
    out = []

    def area(a: int, b: int, c: int) -> float:
        return (x[b] - x[a]) * (y[c] - y[a]) - (y[b] - y[a]) * (x[c] - x[a])

    def is_ear(i: int) -> bool:
        a, b, c = ring[i - 1], ring[i], ring[(i + 1) % len(ring)]
        if area(a, b, c) <= 0:
            return False
        corners = ((x[a], y[a]), (x[b], y[b]), (x[c], y[c]))
        if len(ring) > 64:
            rest = np.array(ring)
            px, py = flat[rest, 0], flat[rest, 1]
            inside = (((x[b] - x[a]) * (py - y[a]) - (y[b] - y[a]) * (px - x[a]) >= 0)
                      & ((x[c] - x[b]) * (py - y[b]) - (y[c] - y[b]) * (px - x[b]) >= 0)
                      & ((x[a] - x[c]) * (py - y[c]) - (y[a] - y[c]) * (px - x[c]) >= 0))
            candidates = rest[inside].tolist()
        else:
            candidates = [p for p in ring if area(a, b, p) >= 0 and area(b, c, p) >= 0 and area(c, a, p) >= 0]
        # Un vértice en el mismo punto que una esquina no estorba: así llegan los agujeros, unidos al borde por una arista doble.
        return all((x[p], y[p]) in corners for p in candidates)

    i = 0
    misses = 0
    while len(ring) > 3:
        if is_ear(i) or misses >= len(ring):  # un polígono que se cruza consigo mismo no tiene orejas: se sigue igualmente
            out.append((ring[i - 1], ring[i], ring[(i + 1) % len(ring)]))
            ring.pop(i)
            i = i % len(ring)
            misses = 0
        else:
            i = (i + 1) % len(ring)
            misses += 1
    out.append(tuple(ring))
    return np.array(out, dtype=np.int64)


# ——— Limpieza ———

def open_edges(faces: np.ndarray, n_vertices: int) -> int:
    """Aristas con una sola cara: 0 en una malla cerrada."""
    if not len(faces):
        return 0
    a = np.concatenate([faces[:, 0], faces[:, 1], faces[:, 2]])
    b = np.concatenate([faces[:, 1], faces[:, 2], faces[:, 0]])
    keys = np.minimum(a, b) * n_vertices + np.maximum(a, b)
    del a, b
    keys.sort()
    new = np.concatenate([[True], keys[1:] != keys[:-1]])
    return int((np.diff(np.append(np.flatnonzero(new), len(keys))) == 1).sum())


def clean(vertices: np.ndarray, faces: np.ndarray, colors: np.ndarray | None, weld: bool = True):
    """Vértices, caras y colores sin lo que estropea una malla buena:

    - Vértices repetidos en el mismo punto. Blender, glTF o un STEP teselado los separan donde cambia la normal, la textura
      o la cara, y la malla parece abierta en cada arista: ni se corta, ni se une, ni la acepta un laminador en un 3MF. Solo
      se funden si así se cierran aristas: dos cuerpos cerrados que se tocan siguen siendo dos.
    - Triángulos con dos esquinas en el mismo vértice (los polos de una esfera, restos de un redondeo): no ocupan nada, y
      lib3mf rechaza el archivo entero.
    """
    if weld:
        points = np.ascontiguousarray(vertices, dtype=np.float32) + np.float32(0)  # −0.0 y 0.0 son el mismo sitio
        keys = points.view(np.dtype((np.void, 12))).reshape(-1)
        unique, index, inverse = np.unique(keys, return_index=True, return_inverse=True)
        if len(unique) < len(vertices):
            welded = inverse.reshape(-1)[faces]
            if open_edges(_proper(faces), len(vertices)) > open_edges(_proper(welded), len(unique)):
                vertices, faces = vertices[index], welded
    keep = _proper_mask(faces)
    if not keep.all():
        faces = faces[keep]
        colors = colors[keep] if colors is not None else None
    return vertices, faces, colors


def _proper_mask(faces: np.ndarray) -> np.ndarray:
    return (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])


def _proper(faces: np.ndarray) -> np.ndarray:
    return faces[_proper_mask(faces)]
