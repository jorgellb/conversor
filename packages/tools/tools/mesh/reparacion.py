"""Los pasos de reparar-stl sobre los vértices y las caras de una pieza (F7-F), con numpy y scipy.

Lo que un arreglo no puede hacer es estropear una pieza buena:

- Los triángulos aplastados que dejan OpenSCAD y muchos CAD en una arista partida en dos no ocupan nada, pero cosen la
  malla: quitarlos la abre. Solo se quitan los que no cosen.
- Una cavidad (un modelo hueco para resina) es una superficie cerrada que mira hacia dentro: girarla hacia fuera la
  convierte en macizo. Se orientan las piezas según quién contiene a quién.
- Al unir las piezas que se atraviesan, las que siguen abiertas se conservan como están.
"""
from __future__ import annotations

import numpy as np

from tools.mesh.poligonos import _ears, open_edges

MAX_LOOP = 5_000  # vértices de un hueco: el recorte por orejas crece con el cuadrado
MAX_LOOP_3D = 200  # si el hueco no es plano ni de lejos, con el cubo
MAX_INSIDE_WORK = 200_000_000
MAX_CROWDED = 50_000  # aristas de más de dos caras que se miran una a una


def directed_keys(faces: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """(aristas con su sentido, las mismas al revés) como enteros."""
    a = np.concatenate([faces[:, 0], faces[:, 1], faces[:, 2]]).astype(np.int64)
    b = np.concatenate([faces[:, 1], faces[:, 2], faces[:, 0]]).astype(np.int64)
    return a * n + b, b * n + a


def is_solid(faces: np.ndarray, n: int) -> bool:
    """Cada arista se recorre tantas veces en un sentido como en el otro: encierra un volumen, aunque dos piezas se toquen
    en una arista (y entonces la compartan cuatro caras)."""
    if not len(faces):
        return False
    forward, back = directed_keys(faces, n)
    return bool(np.array_equal(np.sort(forward), np.sort(back)))


def components(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, int]:
    """(número de pieza de cada cara, cuántas): caras unidas por una arista. Donde coinciden más de dos caras (dos cubos
    pegados), cada una sigue con la que cierra su mismo cuerpo."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = len(vertices)
    forward, back = directed_keys(faces, n)
    keys = np.minimum(forward, back)
    face = np.tile(np.arange(len(faces)), 3)
    order = np.argsort(keys, kind="stable")
    ordered = keys[order]
    starts = np.flatnonzero(np.concatenate([[True], ordered[1:] != ordered[:-1]]))
    uses = np.diff(np.append(starts, len(ordered)))
    pairs = starts[uses == 2]
    left, right = face[order[pairs]], face[order[pairs + 1]]
    crowded = np.flatnonzero(uses > 2)
    if len(crowded):
        extra = []
        for k in crowded[:MAX_CROWDED].tolist():
            around = order[starts[k]:starts[k] + uses[k]]
            extra += _around_edge(vertices, faces, face[around], forward[around] == keys[around], int(ordered[starts[k]]) // n,
                                  int(ordered[starts[k]]) % n)
        for k in crowded[MAX_CROWDED:].tolist():  # demasiadas para mirarlas una a una: todas las de la arista, juntas
            around = face[order[starts[k]:starts[k] + uses[k]]].tolist()
            extra += [(around[0], other) for other in around[1:]]
        if extra:
            more = np.array(extra)
            left, right = np.concatenate([left, more[:, 0]]), np.concatenate([right, more[:, 1]])
    links = coo_matrix((np.ones(len(left), dtype=np.int8), (left, right)), shape=(len(faces), len(faces)))
    count, labels = connected_components(links, directed=False)
    return labels, int(count)


def _around_edge(vertices: np.ndarray, faces: np.ndarray, around: np.ndarray, forward: np.ndarray, a: int, b: int) -> list[tuple[int, int]]:
    """Parejas de caras de un mismo cuerpo alrededor de la arista a→b: desde cada una, girando por su lado de dentro, la
    primera que mira al revés."""
    axis = vertices[b] - vertices[a]
    axis = axis / (np.linalg.norm(axis) or 1.0)
    side = np.cross(axis, np.eye(3)[int(np.argmin(np.abs(axis)))])
    side = side / (np.linalg.norm(side) or 1.0)
    other = np.cross(axis, side)
    tri = faces[around]
    third = vertices[np.where((tri != a) & (tri != b), tri, -1).max(axis=1)] - vertices[a]
    angle = np.arctan2(third @ other, third @ side)
    free = np.flatnonzero(~forward).tolist()
    out = []
    for f in np.flatnonzero(forward).tolist():
        if not free:
            break
        turn = np.mod(angle[f] - angle[free], 2 * np.pi)
        turn[turn < 1e-6] = 2 * np.pi  # pegada a ella por fuera: es la pared del otro cuerpo
        out.append((int(around[f]), int(around[free.pop(int(np.argmin(turn)))])))
    return out


def drop_flat(vertices: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, int]:
    """Quita los triángulos sin superficie que no cosen nada (alguno de sus lados está suelto)."""
    removed = 0
    for _ in range(4):
        tri = vertices[faces]
        sides = np.linalg.norm(tri - np.roll(tri, -1, axis=1), axis=2)
        area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
        flat = area <= 1e-8 * np.maximum(sides.max(axis=1), 1e-30)
        flat |= (faces[:, 0] == faces[:, 1]) | (faces[:, 1] == faces[:, 2]) | (faces[:, 0] == faces[:, 2])
        if not flat.any():
            break
        ends = np.roll(faces, -1, axis=1)
        keys = np.minimum(faces, ends) * len(vertices) + np.maximum(faces, ends)
        _, inverse, uses = np.unique(keys.reshape(-1), return_inverse=True, return_counts=True)
        loose = (uses[inverse.reshape(-1)].reshape(-1, 3) < 2).any(axis=1)
        out = flat & loose
        if not out.any():
            break
        removed += int(out.sum())
        faces = faces[~out]
    return faces, removed


def drop_repeated(faces: np.ndarray) -> tuple[np.ndarray, int]:
    """Caras repetidas: de varias iguales queda una, y dos iguales de sentido contrario (la pared entre dos cubos pegados)
    se anulan."""
    order = np.sort(faces, axis=1)
    turn = -np.sign(faces[:, 1] - faces[:, 0]) * np.sign(faces[:, 2] - faces[:, 1]) * np.sign(faces[:, 0] - faces[:, 2])
    _, inverse, uses = np.unique(order, axis=0, return_inverse=True, return_counts=True)
    if uses.max() == 1:
        return faces, 0
    inverse = inverse.reshape(-1)
    net = np.bincount(inverse, weights=turn).astype(np.int64)
    keep = np.zeros(len(faces), dtype=bool)
    wanted = np.sign(net)[inverse] == turn
    index = np.flatnonzero(wanted)
    _, first = np.unique(inverse[index], return_index=True)
    keep[index[first]] = True
    return faces[keep], int((~keep).sum())


def stitch(vertices: np.ndarray, faces: np.ndarray, tolerance: float) -> tuple[np.ndarray, np.ndarray]:
    """Junta los vértices del borde que casi coinciden: las grietas de un STL escrito con pocos decimales."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    border = np.unique(boundary(faces, len(vertices)))
    if len(border) < 2 or tolerance <= 0:
        return vertices, faces
    pairs = cKDTree(vertices[border]).query_pairs(tolerance, output_type="ndarray")
    if not len(pairs):
        return vertices, faces
    count, labels = connected_components(coo_matrix((np.ones(len(pairs), dtype=np.int8), (pairs[:, 0], pairs[:, 1])),
                                                    shape=(len(border), len(border))), directed=False)
    first = np.full(count, -1)
    first[labels[::-1]] = border[::-1]
    remap = np.arange(len(vertices))
    remap[border] = first[labels]
    new = remap[faces]
    new = new[(new[:, 0] != new[:, 1]) & (new[:, 1] != new[:, 2]) & (new[:, 0] != new[:, 2])]
    better = len(new) and open_edges(new, len(vertices)) < open_edges(faces, len(vertices))
    return (vertices, new) if better else (vertices, faces)


def boundary(faces: np.ndarray, n: int) -> np.ndarray:
    """Aristas con una sola cara, en el sentido en que la recorre."""
    forward, back = directed_keys(faces, n)
    keys = np.minimum(forward, back)
    order = np.argsort(keys, kind="stable")
    ordered = keys[order]
    starts = np.flatnonzero(np.concatenate([[True], ordered[1:] != ordered[:-1]]))
    single = order[starts[np.diff(np.append(starts, len(ordered))) == 1]]
    return np.c_[forward[single] // n, forward[single] % n]


def holes(faces: np.ndarray, n: int) -> int:
    """Cuántos huecos hay: grupos de aristas de borde unidas entre sí."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    edges = boundary(faces, n)
    if not len(edges):
        return 0
    used, local = np.unique(edges, return_inverse=True)
    local = local.reshape(-1, 2)
    return int(connected_components(coo_matrix((np.ones(len(local), dtype=np.int8), (local[:, 0], local[:, 1])), shape=(len(used), len(used))),
                                    directed=False)[0])


def _loops(edges: np.ndarray) -> list[list[int]]:
    """Los contornos de los huecos, en sentido contrario al de las caras que los rodean (el de las que los van a tapar)."""
    after: dict[int, list[int]] = {}
    for a, b in edges.tolist():
        after.setdefault(b, []).append(a)
    loops = []
    while after:
        start = next(iter(after))
        path, seen = [start], {start: 0}
        while True:
            options = after.get(path[-1])
            if not options:
                break  # borde sin salida: caras con el sentido cambiado
            nxt = options.pop()
            if not options:
                del after[path[-1]]
            if nxt in seen:  # el camino pasa otra vez por un vértice: ahí se cierra un hueco
                at = seen[nxt]
                loops.append(path[at:])
                for v in path[at + 1:]:
                    del seen[v]
                path = path[:at + 1]
                if not after.get(nxt):
                    break
            else:
                seen[nxt] = len(path)
                path.append(nxt)
    return [loop for loop in loops if len(loop) >= 3]


def fill(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Tapa los huecos: con una cara plana recortada en triángulos si el contorno se puede ver entero desde un lado, y si
    no, con la superficie más pequeña que lo cubre."""
    new = []
    for loop in _loops(boundary(faces, len(vertices))):
        points = vertices[loop]
        if len(loop) == 3:
            new.append(np.array([loop], dtype=np.int64))
            continue
        if len(loop) > MAX_LOOP:
            continue
        normal = np.cross(points - points[0], np.roll(points, -1, axis=0) - points[0]).sum(axis=0)
        ears = _ears(points, normal) if np.abs(normal).max() > 0 else None
        if ears is not None:
            tri = points[ears]
            side = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]) @ normal
            if (side < -1e-9 * float(normal @ normal)).any():
                ears = None
        if ears is None and len(loop) <= MAX_LOOP_3D:
            ears = _least_area(points)
        if ears is not None:
            new.append(np.asarray(loop, dtype=np.int64)[ears])
    return np.vstack([faces, *new]) if new else faces


def _least_area(points: np.ndarray) -> np.ndarray:
    """Triangulación de menor superficie de un contorno en el espacio (Barequet y Sharir), por programación dinámica."""
    n = len(points)
    cost = np.zeros((n, n))
    split = np.zeros((n, n), dtype=np.int64)
    for width in range(2, n):
        for i in range(n - width):
            k = i + width
            mid = np.arange(i + 1, k)
            area = np.linalg.norm(np.cross(points[mid] - points[i], points[k] - points[i]), axis=1) / 2
            total = cost[i, mid] + cost[mid, k] + area
            best = int(np.argmin(total))
            cost[i, k], split[i, k] = total[best], mid[best]
    out, stack = [], [(0, n - 1)]
    while stack:
        i, k = stack.pop()
        if k - i < 2:
            continue
        m = int(split[i, k])
        out.append((i, m, k))
        stack += [(i, m), (m, k)]
    return np.array(out, dtype=np.int64)


def _inside(point: np.ndarray, tri: np.ndarray) -> bool:
    """Si la superficie cerrada `tri` rodea el punto (suma de ángulos sólidos)."""
    total = 0.0
    for k in range(0, len(tri), 500_000):
        a, b, c = np.moveaxis(tri[k:k + 500_000] - point, 1, 0)
        la, lb, lc = (np.linalg.norm(x, axis=1) for x in (a, b, c))
        top = np.einsum("ij,ij->i", a, np.cross(b, c))
        low = la * lb * lc + np.einsum("ij,ij->i", a, b) * lc + np.einsum("ij,ij->i", b, c) * la + np.einsum("ij,ij->i", a, c) * lb
        total += float(np.arctan2(top, low).sum()) * 2
    return abs(total) > 2 * np.pi


class Bodies:
    """Las piezas sueltas de una malla: tamaño, volumen con signo y dentro de cuál está cada una."""

    def __init__(self, vertices: np.ndarray, faces: np.ndarray):
        self.labels, self.count = components(vertices, faces)
        order = np.argsort(self.labels, kind="stable")
        self.sizes = np.bincount(self.labels, minlength=self.count)
        self.faces = np.split(order, np.cumsum(self.sizes)[:-1])
        tri = vertices[faces]
        low = np.full((self.count, 3), np.inf)
        high = np.full((self.count, 3), -np.inf)
        np.minimum.at(low, self.labels, tri.min(axis=1))
        np.maximum.at(high, self.labels, tri.max(axis=1))
        self.low, self.high = low, high
        self.diagonal = np.linalg.norm(high - low, axis=1)
        local = tri - low[self.labels][:, None, :]  # respecto de su esquina: con la malla lejos del origen se perdían decimales
        self.volume = np.bincount(self.labels, weights=np.einsum("ij,ij->i", local[:, 0], np.cross(local[:, 1], local[:, 2])) / 6,
                                  minlength=self.count)
        self.closed = np.array([is_solid(faces[idx], len(vertices)) for idx in self.faces]) if self.count <= 10_000 else np.zeros(self.count, bool)
        self._vertices, self._mesh = vertices, faces

    def parents(self) -> np.ndarray:
        """La pieza cerrada más pequeña que rodea a cada una; −1 si ninguna."""
        parent = np.full(self.count, -1)
        if self.count > 5_000:
            return parent
        box = np.prod(np.maximum(self.high - self.low, 0), axis=1)
        work = 0
        for child in range(self.count):
            around = np.flatnonzero((self.low <= self.low[child]).all(axis=1) & (self.high >= self.high[child]).all(axis=1) & self.closed)
            for candidate in around[np.argsort(box[around], kind="stable")].tolist():
                if candidate == child or box[candidate] <= box[child] or work > MAX_INSIDE_WORK:
                    continue
                work += int(self.sizes[candidate])
                point = self._vertices[self._mesh[self.faces[child][0]]].mean(axis=0)
                if _inside(point, self._vertices[self._mesh[self.faces[candidate]]]):
                    parent[child] = candidate
                    break
        return parent


def orient(vertices: np.ndarray, faces: np.ndarray, bodies: Bodies, parent: np.ndarray) -> np.ndarray:
    """Las piezas de fuera, con las caras hacia fuera; las de dentro siguen siendo cavidad o macizo respecto de la que las
    contiene."""
    sign = np.where(bodies.volume < 0, -1, 1)
    flip = np.zeros(bodies.count, dtype=bool)
    for body in np.argsort(-bodies.diagonal, kind="stable").tolist():  # las que contienen, antes que las contenidas
        flip[body] = flip[parent[body]] if parent[body] >= 0 else sign[body] < 0
    turned = flip[bodies.labels]
    faces = faces.copy()
    faces[turned] = faces[turned][:, ::-1]
    return faces
