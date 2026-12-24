"""Lectura propia de PLY (ASCII y binario de los dos órdenes de bytes) con numpy.

trimesh no abría un PLY binario con caras de distinto número de lados, que es lo que guarda Blender en cuanto el modelo
mezcla triángulos y cuadriláteros, y en uno ASCII cambiaba el orden de las caras sin cambiar el de sus colores. El color
sale de cada cara o, si no lo tiene, de la media de sus vértices.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from core.errors import ErrorCode, ToolError
from tools.mesh.formats import Model, Part
from tools.mesh.poligonos import triangulate

TYPES = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2", "ushort": "u2", "uint16": "u2",
         "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4", "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}
INDEX_NAMES = ("vertex_indices", "vertex_index")
RED = re.compile(r"^(diffuse_)?red$|^r$")


class _Element:
    def __init__(self, name: str, count: int):
        self.name, self.count = name, count
        self.props: list[tuple[str, str, str | None]] = []  # (nombre, tipo, tipo de la cuenta si es una lista)
        self.columns: dict[str, np.ndarray] = {}
        self.lists: dict[str, tuple[np.ndarray, np.ndarray]] = {}  # (valores seguidos, cuántos por fila)


def _header(f) -> tuple[str, list[_Element], bool]:
    kind, elements, texture = "", [], False
    if f.readline(16).strip() != b"ply":
        raise ToolError(ErrorCode.CORRUPT_FILE, "PLY no válido")
    while (line := f.readline(65536)):
        words = line.decode("ascii", "replace").split()
        if not words:
            continue
        if words[0] == "end_header":
            break
        if words[0] == "format" and len(words) > 1:
            kind = words[1]
        elif words[0] == "comment" and len(words) > 1 and words[1].lower() == "texturefile":
            texture = True
        elif words[0] == "element" and len(words) == 3 and words[2].isdigit():
            elements.append(_Element(words[1], int(words[2])))
        elif words[0] == "property" and elements:
            if len(words) == 5 and words[1] == "list" and words[2] in TYPES and words[3] in TYPES:
                elements[-1].props.append((words[4], TYPES[words[3]], TYPES[words[2]]))
            elif len(words) == 3 and words[1] in TYPES:
                elements[-1].props.append((words[2], TYPES[words[1]], None))
            else:
                raise ToolError(ErrorCode.CORRUPT_FILE, "PLY con una propiedad no válida")
    if kind not in ("ascii", "binary_little_endian", "binary_big_endian"):
        raise ToolError(ErrorCode.CORRUPT_FILE, "PLY no válido")
    return kind, elements, texture


def _read_binary(el: _Element, data: np.ndarray, at: int, order: str) -> int:
    """Lee las filas del elemento desde `at` y devuelve dónde acaban. Las filas seguidas con listas del mismo largo se leen
    de una vez: un PLY de solo triángulos es un único tramo."""
    pieces: list[np.ndarray] = []
    done, step = 0, el.count
    while done < el.count:
        # El tipo de la fila según lo que miden sus listas en la primera del tramo.
        fields, offset = [], at
        for n, (_name, kind, counter) in enumerate(el.props):
            if counter is not None:
                size = np.dtype(counter).itemsize
                if offset + size > len(data):
                    raise ToolError(ErrorCode.CORRUPT_FILE, "PLY incompleto")
                length = int(np.frombuffer(data[offset:offset + size].tobytes(), order + counter)[0])
                if length < 0 or length > 1_000_000:
                    raise ToolError(ErrorCode.CORRUPT_FILE, "PLY con una lista no válida")
                fields += [(f"n{n}", order + counter), (f"p{n}", order + kind, (length,))]
                offset += size + length * np.dtype(kind).itemsize
            else:
                fields.append((f"p{n}", order + kind))
                offset += np.dtype(kind).itemsize
        row = np.dtype(fields)
        if row.itemsize == 0:
            return at
        many = min(step, el.count - done, (len(data) - at) // row.itemsize)
        if many < 1:
            raise ToolError(ErrorCode.CORRUPT_FILE, "PLY incompleto")
        rows = data[at:at + many * row.itemsize].view(row)
        same = np.ones(many, dtype=bool)
        for n, (_name, _kind, counter) in enumerate(el.props):
            if counter is not None:
                same &= rows[f"n{n}"] == rows[f"n{n}"][0]
        run = many if same.all() else int(np.argmin(same))
        pieces.append(rows[:run])
        at += run * row.itemsize
        done += run
        step = max(64, run * 4)  # tras un cambio de largo, tramos cortos que crecen mientras no vuelva a cambiar
    for n, (name, kind, counter) in enumerate(el.props):
        if counter is None:
            el.columns[name] = np.concatenate([p[f"p{n}"] for p in pieces]) if pieces else np.zeros(0)
        else:
            el.lists[name] = (np.concatenate([p[f"p{n}"].reshape(-1) for p in pieces]) if pieces else np.zeros(0, np.int64),
                              np.concatenate([np.full(len(p), p[f"p{n}"].shape[1], np.int64) for p in pieces]) if pieces else np.zeros(0, np.int64))
    return at


def _read_ascii(el: _Element, f) -> None:
    rows = []
    while len(rows) < el.count:
        line = f.readline()
        if not line:
            raise ToolError(ErrorCode.CORRUPT_FILE, "PLY incompleto")
        if line.strip():
            rows.append(line)
    try:
        if not any(counter for _n, _k, counter in el.props):
            table = np.array([row.split()[:len(el.props)] for row in rows], dtype=np.float64).reshape(len(rows), len(el.props))
            for n, (name, kind, _counter) in enumerate(el.props):
                el.columns[name] = table[:, n].astype(kind)
            return
        values: list[list[bytes]] = [[] for _ in el.props]
        counts: list[list[int]] = [[] for _ in el.props]
        for row in rows:
            words, at = row.split(), 0
            for n, (_name, _kind, counter) in enumerate(el.props):
                length = 1
                if counter is not None:
                    length = int(words[at])
                    at += 1
                    counts[n].append(length)
                if at + length > len(words):
                    raise ValueError(row)
                values[n] += words[at:at + length]
                at += length
        for n, (name, kind, counter) in enumerate(el.props):
            column = np.array(values[n], dtype=np.float64).astype(kind)
            if counter is None:
                el.columns[name] = column
            else:
                el.lists[name] = (column, np.array(counts[n], dtype=np.int64))
    except (ValueError, IndexError, OverflowError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "PLY con una fila no válida") from exc


def _colors(el: _Element) -> np.ndarray | None:
    red = next((name for name in el.columns if RED.match(name)), None)
    if red is None:
        return None
    names = [red] + ([red.replace("red", c) for c in ("green", "blue")] if "red" in red else ["g", "b"])
    alpha = next((a for a in ("alpha", "diffuse_alpha", "a") if a in el.columns), None)
    if any(n not in el.columns for n in names):
        return None
    out = []
    for name in names + ([alpha] if alpha else []):
        column = el.columns[name]
        scale = 255.0 if column.dtype.kind == "f" else 255 / 65535 if column.dtype.itemsize == 2 else 1.0
        out.append(np.clip(np.round(column.astype(np.float64) * scale), 0, 255).astype(np.uint8))
    if alpha is None:
        out.append(np.full(len(out[0]), 255, np.uint8))
    return np.stack(out, axis=1)


def read_ply(path: Path, max_triangles: int) -> Model:
    with open(path, "rb") as f:
        kind, elements, texture = _header(f)
        wanted = {"vertex", "face"}
        if kind == "ascii":
            for el in elements:
                _read_ascii(el, f)
                wanted.discard(el.name)
                if not wanted:
                    break
        else:
            data = np.fromfile(f, dtype=np.uint8)
            at, order = 0, "<" if kind.endswith("little_endian") else ">"
            for el in elements:
                at = _read_binary(el, data, at, order)
                wanted.discard(el.name)
                if not wanted:
                    break
            del data
    found = {el.name: el for el in elements}
    vertex, face = found.get("vertex"), found.get("face")
    index = next((n for n in INDEX_NAMES if face is not None and n in face.lists), None)
    if vertex is None or face is None or index is None or not all(c in vertex.columns for c in "xyz") or not face.count:
        raise ToolError(ErrorCode.CORRUPT_FILE, "El archivo no tiene ninguna malla")
    vertices = np.stack([vertex.columns[c].astype(np.float64) for c in "xyz"], axis=1)
    indices, counts = face.lists[index]
    if int(np.maximum(counts - 2, 0).sum()) > max_triangles:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "mesh_triangles")
    if not np.isfinite(vertices).all():
        raise ToolError(ErrorCode.CORRUPT_FILE, "PLY con coordenadas no válidas")
    faces, polygon = triangulate(vertices, indices, counts)
    if not len(faces) or faces.min() < 0 or faces.max() >= len(vertices):
        raise ToolError(ErrorCode.CORRUPT_FILE, "PLY con caras que apuntan a vértices que no existen")
    colors = _colors(face)
    if colors is not None:
        colors = colors[polygon]
    else:
        table = _colors(vertex)
        colors = np.round(table[faces].astype(np.float32).mean(axis=1)).astype(np.uint8) if table is not None else None
    model = Model(parts=[Part(path.stem, vertices, faces, colors)])
    if texture:
        model.lost.add("textures")
    return model
