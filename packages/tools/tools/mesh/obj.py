"""Lectura propia de OBJ y OFF con numpy, por bloques.

trimesh juntaba los objetos de un OBJ y los volvía a partir por material, triangulaba en abanico las caras cóncavas y no
leía un OFF con polígonos de más de cuatro lados. Aquí, del OBJ salen:

- Una pieza por cada `o`. Fusion y 3ds Max separan los cuerpos con `g`, pero otros programas usan `g` para las zonas de una
  misma pieza: los grupos solo son piezas si cada uno está cerrado por su cuenta.
- El color de cada vértice, si va en su línea (`v x y z r g b`). Los materiales están en un .mtl aparte: no se lee ningún
  otro archivo del disco (12.3), y si el OBJ lo nombra se avisa.
"""
from __future__ import annotations

import re
import warnings
from pathlib import Path

import numpy as np

from core.errors import ErrorCode, ToolError
from tools.mesh.formats import MAX_PARTS, Model, Part
from tools.mesh.poligonos import open_edges, triangulate

BLOCK = 8 * 1024 * 1024
SLASHES = re.compile(rb"/[^\s]*")


def _numbers(text: bytes) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)  # numpy avisa así de que hay algo que no es un número
        try:
            return np.fromstring(text, dtype=np.float64, sep=" ") if text.strip() else np.zeros(0)
        except (ValueError, DeprecationWarning) as exc:
            raise ToolError(ErrorCode.CORRUPT_FILE, "Número no válido en el modelo") from exc


def _vertex_block(lines: list[bytes]) -> tuple[np.ndarray, np.ndarray | None]:
    """(posiciones, colores): 3 columnas; 4 con la w; 6 con el color, o 7 con las dos cosas."""
    width = len(lines[0].split())
    flat = _numbers(b" ".join(lines))
    if width not in (3, 4, 6, 7) or len(flat) != width * len(lines):
        rows = [line.split() for line in lines]
        if min(len(r) for r in rows) < 3:
            raise ToolError(ErrorCode.CORRUPT_FILE, "OBJ con vértices incompletos")
        colored = min(len(r) for r in rows) >= 6
        width = 6 if colored else 3
        flat = _numbers(b" ".join(b" ".join(r[:3] + r[len(r) - 3:] if colored else r[:3]) for r in rows))
    table = flat.reshape(-1, width)
    return table[:, :3], table[:, -3:].astype(np.float32) if width >= 6 else None


class _Obj:
    def __init__(self) -> None:
        self.vertices: list[np.ndarray] = []
        self.colors: list[np.ndarray | None] = []
        self.n_vertices = 0
        self.indices: list[np.ndarray] = []
        self.counts: list[np.ndarray] = []
        self.owners: list[np.ndarray] = []
        self.pieces: list[tuple[int, str, str]] = [(0, "", "")]  # (número de objeto, su nombre, grupo) de cada tramo de caras
        self.last = 0  # tramo en el que acaba el bloque anterior
        self.library = False  # nombra un .mtl

    def block(self, data: bytes) -> None:
        if b"\\" in data:
            data = re.sub(rb"\\\r?\n", b" ", data)  # una línea que sigue en la siguiente
        verts: list[bytes] = []
        faces: list[bytes] = []
        seen: list[int] = []  # vértices leídos antes de cada cara, para los índices negativos
        owners: list[tuple[int, int]] = []
        relative = b" -" in data or b"\t-" in data
        before = self.n_vertices
        for line in data.split(b"\n"):
            head = line[:2]
            if head == b"v ":
                verts.append(line[2:])
            elif head == b"f ":
                faces.append(line[2:])
                if relative:
                    seen.append(before + len(verts))
            elif head in (b"vn", b"vt", b"s ", b"# ", b""):
                continue
            else:
                key, _, rest = line.strip().replace(b"\t", b" ").partition(b" ")
                if key == b"v":
                    verts.append(rest)
                elif key == b"f":
                    faces.append(rest)
                    if relative:
                        seen.append(before + len(verts))
                elif key in (b"o", b"g"):
                    name = rest.strip().decode("utf-8", "replace")
                    old = self.pieces[-1]
                    # Cada `o` empieza otro objeto aunque repita el nombre; un `g` repetido sigue con el mismo grupo.
                    self.pieces.append((old[0] + 1, name, "") if key == b"o" else (old[0], old[1], name))
                    owners.append((len(faces), len(self.pieces) - 1))
                elif key == b"mtllib":
                    self.library = True
        if verts:
            points, colors = _vertex_block(verts)
            self.vertices.append(points)
            self.colors.append(colors)
            self.n_vertices += len(points)
        if faces:
            text = SLASHES.sub(b"", b"\n".join(faces))
            counts = np.array([len(line.split()) for line in text.split(b"\n")], dtype=np.int64)
            index = _numbers(text.replace(b"\n", b" ")).astype(np.int64)
            if counts.sum() != len(index) or (index == 0).any():
                raise ToolError(ErrorCode.CORRUPT_FILE, "OBJ con caras no válidas")
            if relative and (index < 0).any():
                known = np.repeat(np.array(seen, dtype=np.int64), counts)
                index = np.where(index < 0, known + index, index - 1)
            else:
                index -= 1
            marks = np.zeros(len(faces) + 1, dtype=np.int64)
            for at, piece in owners:
                marks[at] = piece
            running = np.maximum.accumulate(np.concatenate([[self.last], marks[:-1]]))  # hasta el siguiente `o` o `g`
            self.indices.append(index)
            self.counts.append(counts)
            self.owners.append(running[1:])
        self.last = len(self.pieces) - 1


def read_obj(path: Path) -> Model:
    reader = _Obj()
    tail = b""
    with open(path, "rb") as f:
        while chunk := f.read(BLOCK):
            data = tail + chunk
            cut = data.rfind(b"\n")
            while cut > 0 and data[:cut].endswith((b"\\", b"\\\r")):
                cut = data.rfind(b"\n", 0, cut)
            if cut < 0:
                tail = data
                continue
            reader.block(data[:cut + 1])
            tail = data[cut + 1:]
    if tail.strip():
        reader.block(tail)
    if not reader.indices or not reader.vertices:
        raise ToolError(ErrorCode.CORRUPT_FILE, "El archivo no tiene ninguna malla")
    vertices = np.concatenate(reader.vertices)
    colors = np.concatenate(reader.colors) if all(c is not None for c in reader.colors) else None  # type: ignore[arg-type]
    indices, counts, owners = np.concatenate(reader.indices), np.concatenate(reader.counts), np.concatenate(reader.owners)
    if len(indices) and (indices.min() < 0 or indices.max() >= len(vertices)):
        raise ToolError(ErrorCode.CORRUPT_FILE, "OBJ con caras que apuntan a vértices que no existen")
    if not np.isfinite(vertices).all():
        raise ToolError(ErrorCode.CORRUPT_FILE, "OBJ con coordenadas no válidas")
    faces, polygon = triangulate(vertices, indices, counts)
    if not len(faces):
        raise ToolError(ErrorCode.CORRUPT_FILE, "El archivo no tiene ninguna malla")
    owner = owners[polygon]
    face_colors = None
    if colors is not None:
        table = colors if colors.max() > 1.0 else colors * 255
        rgb = np.clip(np.round(table[faces].mean(axis=1)), 0, 255).astype(np.uint8)
        face_colors = np.c_[rgb, np.full(len(faces), 255, np.uint8)]
    model = Model(parts=[])
    if reader.library and colors is None:
        model.lost.add("mtl")
    for name, idx in _pieces(reader.pieces, owner, faces, vertices, path.stem):
        used, local = np.unique(faces[idx], return_inverse=True)
        model.parts.append(Part(name, vertices[used], local.reshape(-1, 3).astype(np.int64),
                                face_colors[idx] if face_colors is not None else None))
    return model


def _pieces(pieces: list[tuple[int, str, str]], owner: np.ndarray, faces: np.ndarray, vertices: np.ndarray, stem: str):
    """[(nombre, caras)]: por objetos; por grupos si no hay más de un objeto y cada grupo es un cuerpo cerrado."""
    def split(key: int, name: int) -> list[tuple[str, np.ndarray]]:
        codes: dict = {}
        names = {}
        for piece in pieces:
            names[codes.setdefault(piece[key], len(codes))] = piece[name]
        code = np.array([codes[p[key]] for p in pieces], dtype=np.int64)[owner]
        order = np.argsort(code, kind="stable")
        parts = np.split(order, np.cumsum(np.bincount(code, minlength=len(codes)))[:-1])
        return [(names[n], idx) for n, idx in enumerate(parts) if len(idx)]

    found = split(0, 1)
    if len(found) == 1:
        groups = split(2, 2)
        if 1 < len(groups) <= 1000:
            _, where = np.unique(vertices.astype(np.float32) + np.float32(0), axis=0, return_inverse=True)
            welded = where.reshape(-1)[faces]
            if all(open_edges(welded[idx], len(vertices)) == 0 for _name, idx in groups):
                found = groups
    if len(found) > MAX_PARTS:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "mesh_triangles")
    return [(name or (stem if len(found) == 1 else f"objeto-{n}"), idx) for n, (name, idx) in enumerate(found, start=1)]


def read_off(path: Path) -> Model:
    """OFF y COFF en texto: vértices (con color o sin él) y polígonos de cualquier número de lados, con su color si lo traen."""
    lines = []
    with open(path, "rb") as f:
        for raw in f:
            line = raw.split(b"#", 1)[0].strip()
            if line:
                lines.append(line)
    try:
        head = lines[0].split()
        rest = head[1:] if head[0].upper().endswith(b"OFF") else head
        at = 1
        if not rest:
            rest, at = lines[1].split(), 2
        n_vertices, n_faces = int(rest[0]), int(rest[1])
        rows = [line.split() for line in lines[at:at + n_vertices]]
        width = min(len(r) for r in rows)
        table = np.array([r[:width] for r in rows], dtype=np.float64)
        vertices = table[:, :3]
        counts, index, colors = [], [], []
        for line in lines[at + n_vertices:at + n_vertices + n_faces]:
            words = line.split()
            n = int(words[0])
            index += [int(w) for w in words[1:n + 1]]
            counts.append(n)
            colors.append(words[n + 1:n + 5])
    except (IndexError, ValueError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "OFF ilegible") from exc
    if len(vertices) != n_vertices or len(counts) != n_faces or not np.isfinite(vertices).all():
        raise ToolError(ErrorCode.CORRUPT_FILE, "OFF ilegible")
    faces, polygon = triangulate(vertices, np.array(index, dtype=np.int64), np.array(counts, dtype=np.int64))
    if not len(faces) or faces.min() < 0 or faces.max() >= len(vertices):
        raise ToolError(ErrorCode.CORRUPT_FILE, "El archivo no tiene ninguna malla")
    face_colors = None
    if any(len(c) >= 3 for c in colors):
        table = np.array([_rgba(c) for c in colors], dtype=np.uint8)
        face_colors = table[polygon]
    elif head[0].upper().startswith(b"C") and width in (6, 7):
        rgb = table[:, 3:6] if table[:, 3:6].max() > 1.0 else table[:, 3:6] * 255
        rgb = np.clip(np.round(rgb[faces].mean(axis=1)), 0, 255).astype(np.uint8)
        face_colors = np.c_[rgb, np.full(len(faces), 255, np.uint8)]
    return Model(parts=[Part(path.stem, vertices, faces, face_colors)])


def _rgba(words: list[bytes]) -> tuple[int, int, int, int]:
    """Enteros de 0 a 255 o decimales de 0 a 1, según cómo estén escritos."""
    if len(words) < 3:
        return (200, 200, 200, 255)
    try:
        scale = 255.0 if any(b"." in w for w in words) else 1.0
        values = [int(round(max(0.0, min(255.0, float(w) * scale)))) for w in words]
    except ValueError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "OFF ilegible") from exc
    return tuple(values + [255] * (4 - len(values)))  # type: ignore[return-value]
