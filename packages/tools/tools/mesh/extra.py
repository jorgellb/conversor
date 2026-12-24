"""Formatos de F7-B (7.18, D-248): AMF propio, GLB y glTF (leídos con trimesh y escritos aquí), y FBX, DAE y 3DS con assimp en un proceso hijo.

Ejes: STL, OBJ, PLY, 3MF y AMF se usan con Z vertical (la impresión 3D); glTF lo define con Y vertical y assimp deja FBX,
DAE y 3DS con Y vertical, así que al pasar de unos a otros se gira (`Model.up`), salvo que se pida conservar los ejes.
Unidades: glTF en metros (su especificación), DAE en metros tras aplicar su `<unit>` (assimp lo hace), FBX con su
`UnitScaleFactor` (centímetros por unidad) y 3DS sin unidades.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import struct
import sys
import zipfile
from pathlib import Path

import numpy as np
from lxml import etree

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip
from tools.mesh.formats import Model, Part, merged

PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
AMF_UNITS = {"millimeter": 1.0, "inch": 25.4, "feet": 304.8, "meter": 1000.0, "micron": 0.001}
UNIT_TO_AMF = {"mm": "millimeter", "cm": "millimeter", "m": "meter", "in": "inch"}
DEFAULT_COLOR = (200, 200, 200, 255)


# ——— Ejes ———

def y_to_z(v: np.ndarray) -> np.ndarray:
    """De Y vertical (glTF, FBX, DAE, 3DS por assimp) a Z vertical: (x, y, z) → (x, −z, y)."""
    return np.c_[v[:, 0], -v[:, 2], v[:, 1]]


def z_to_y(v: np.ndarray) -> np.ndarray:
    return np.c_[v[:, 0], v[:, 2], -v[:, 1]]


def reorient(model: Model, up: str) -> bool:
    """Deja el modelo con el eje vertical `up` («y» o «z»); devuelve si ha girado algo."""
    if model.up == up or model.up is None:
        return False
    for part in model.parts:
        part.vertices = y_to_z(part.vertices) if up == "z" else z_to_y(part.vertices)
    model.up = up
    return True


# ——— AMF (ISO/ASTM 52915) ———

def _amf_root(path: Path):
    """El XML del AMF, plano o comprimido en ZIP (un solo .amf dentro, como lo guarda PrusaSlicer)."""
    if zipfile.is_zipfile(path):
        check_zip(path)
        with zipfile.ZipFile(path) as zf:
            members = [i for i in zf.infolist() if not i.is_dir()]
            if len(members) != 1:
                raise ToolError(ErrorCode.CORRUPT_FILE, "El AMF comprimido debe llevar un solo archivo")
            if members[0].file_size > 512 * 1024 * 1024:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, "AMF de más de 512 MB descomprimido")
            with zf.open(members[0]) as f:
                return _parse(f)
    with open(path, "rb") as f:
        return _parse(f)


def _parse(fobj):
    try:
        tree = etree.parse(fobj, PARSER)
    except etree.XMLSyntaxError as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "AMF ilegible") from exc
    if tree.docinfo.doctype or tree.docinfo.internalDTD is not None:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xml_entities")
    root = tree.getroot()
    if etree.QName(root).localname.lower() != "amf":
        raise ToolError(ErrorCode.CORRUPT_FILE, "No es un AMF")
    return root


def _children(el, name: str):
    return [c for c in el if isinstance(c.tag, str) and etree.QName(c).localname.lower() == name]


def _child(el, name: str):
    found = _children(el, name)
    return found[0] if found else None


def _num(el, name: str, default: float = 0.0) -> float:
    c = _child(el, name)
    try:
        return float(c.text) if c is not None and c.text else default
    except ValueError:
        return default


def _color(el) -> tuple[int, int, int, int] | None:
    c = _child(el, "color")
    if c is None:
        return None
    vals = [_num(c, k, 1.0 if k == "a" else 0.0) for k in ("r", "g", "b", "a")]
    return tuple(int(round(max(0.0, min(1.0, v)) * 255)) for v in vals)  # type: ignore[return-value]


def _rotation(rx: float, ry: float, rz: float) -> np.ndarray:
    x, y, z = np.radians([rx, ry, rz])
    cx, sx, cy, sy, cz, sz = np.cos(x), np.sin(x), np.cos(y), np.sin(y), np.cos(z), np.sin(z)
    rot_x = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    rot_y = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rot_z = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return rot_z @ rot_y @ rot_x


def read_amf(path: Path, max_triangles: int) -> Model:
    root = _amf_root(path)
    unit_mm = AMF_UNITS.get((root.get("unit") or "millimeter").lower(), 1.0)
    materials = {m.get("id"): _color(m) for m in _children(root, "material")}
    objects: dict[str, list[Part]] = {}
    total = 0
    modifiers = False
    for obj in _children(root, "object"):
        mesh = _child(obj, "mesh")
        if mesh is None:
            continue
        vertices_el = _child(mesh, "vertices")
        coords = []
        for vertex in _children(vertices_el, "vertex") if vertices_el is not None else []:
            c = _child(vertex, "coordinates")
            coords.append((_num(c, "x"), _num(c, "y"), _num(c, "z")) if c is not None else (0.0, 0.0, 0.0))
        verts = np.array(coords, dtype=np.float64).reshape(-1, 3)
        obj_color = _color(obj)
        faces, colors = [], []
        for volume in _children(mesh, "volume"):
            if _is_modifier(volume):
                modifiers = True
                continue
            color = _color(volume) or materials.get(volume.get("materialid")) or obj_color
            for tri in _children(volume, "triangle"):
                total += 1
                if total > max_triangles and not _children(root, "constellation"):  # con constelaciones cuentan las instancias
                    raise ToolError(ErrorCode.LIMIT_EXCEEDED, "mesh_triangles")
                faces.append((int(_num(tri, "v1", -1)), int(_num(tri, "v2", -1)), int(_num(tri, "v3", -1))))
                colors.append(color)
        if not faces:
            continue
        f = np.array(faces, dtype=np.int64)
        if f.min() < 0 or f.max() >= len(verts):
            raise ToolError(ErrorCode.CORRUPT_FILE, "AMF con triángulos que apuntan a vértices que no existen")
        has_color = any(c is not None for c in colors)
        cols = np.array([c or DEFAULT_COLOR for c in colors], dtype=np.uint8) if has_color else None
        # PrusaSlicer pone delante los ajustes de impresión («slic3r.extruder»): el nombre es el que lo dice.
        name = next((m.text for m in _children(obj, "metadata") if m.get("type") == "name" and m.text), None) or f"objeto-{obj.get('id')}"
        objects[obj.get("id") or str(len(objects))] = [Part(name[:120], verts, f, cols)]
    if not objects:
        raise ToolError(ErrorCode.CORRUPT_FILE, "El AMF no tiene ninguna malla")
    parts: list[Part] = []
    constellations = _children(root, "constellation")
    if constellations:
        total = 0  # se cuentan las instancias, no los objetos (D-256: los AMF de PrusaSlicer siempre tienen constelación)
        for const in constellations:
            for inst in _children(const, "instance"):
                base = objects.get(inst.get("objectid"))
                if not base:
                    continue
                total += sum(len(p.faces) for p in base)
                if total > max_triangles:
                    raise ToolError(ErrorCode.LIMIT_EXCEEDED, "mesh_triangles")
                rot = _rotation(_num(inst, "rx"), _num(inst, "ry"), _num(inst, "rz"))
                delta = np.array([_num(inst, "deltax"), _num(inst, "deltay"), _num(inst, "deltaz")])
                for p in base:
                    parts.append(Part(p.name, p.vertices @ rot.T + delta, p.faces, p.colors))
    if not parts:
        parts = [p for ps in objects.values() for p in ps]
    return Model(parts, unit_mm, {"modifiers"} if modifiers else set(), "z")


def _is_modifier(volume) -> bool:
    """Los volúmenes que PrusaSlicer guarda en el AMF y no se imprimen: modificadores y bloqueadores de soportes."""
    data = {m.get("type"): (m.text or "").strip() for m in _children(volume, "metadata")}
    return data.get("slic3r.modifier") == "1" or data.get("slic3r.volume_type") in ("ParameterModifier", "SupportEnforcer", "SupportBlocker")


def write_amf(model: Model, dst: Path, unit: str) -> None:
    """AMF comprimido en ZIP (como PrusaSlicer), escrito por trozos dentro del ZIP: un objeto por pieza, un volumen por
    color y un material por color (D-256: montar el árbol XML entero costaba 1,7 KB por triángulo)."""
    from tools.mesh.formats import color_groups

    factor = 10.0 if unit == "cm" else 1.0  # AMF no tiene centímetros: se guarda en milímetros
    amf_unit = UNIT_TO_AMF.get(unit, "millimeter")
    palette: dict[tuple[int, ...], str] = {}
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf, zf.open(dst.stem + ".amf", "w") as raw:
        out = io.TextIOWrapper(raw, encoding="utf-8", newline="\n")
        out.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<amf unit="{amf_unit}" version="1.1">\n'
                  '<metadata type="producer">Conversor 3D</metadata>\n')
        for n, part in enumerate(model.parts, start=1):
            out.write(f'<object id="{n}"><metadata type="name">{xml_escape(part.name)}</metadata><mesh><vertices>\n')
            verts = part.vertices * factor
            step = 200_000
            for k in range(0, len(verts), step):
                out.write("".join(f"<vertex><coordinates><x>{x:.6g}</x><y>{y:.6g}</y><z>{z:.6g}</z></coordinates></vertex>\n"
                                  for x, y, z in verts[k:k + step].tolist()))
            out.write("</vertices>\n")
            for color, idx in color_groups(part.colors, len(part.faces)):
                attr = ""
                if color is not None:
                    palette.setdefault(color, str(len(palette) + 1))
                    attr = f' materialid="{palette[color]}"'
                out.write(f"<volume{attr}>\n")
                faces = part.faces[idx]
                for k in range(0, len(faces), step):
                    out.write("".join(f"<triangle><v1>{a}</v1><v2>{b}</v2><v3>{c}</v3></triangle>\n" for a, b, c in faces[k:k + step].tolist()))
                out.write("</volume>\n")
            out.write("</mesh></object>\n")
        for color, mid in palette.items():
            r, g, b, a = (v / 255 for v in color)
            out.write(f'<material id="{mid}"><color><r>{r:.4f}</r><g>{g:.4f}</g><b>{b:.4f}</b><a>{a:.4f}</a></color></material>\n')
        out.write("</amf>\n")
        out.flush()
        out.detach()


def xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ——— glTF y GLB ———

GLB_JSON, GLB_BIN = 0x4E4F534A, 0x004E4942


class _NoFiles:
    """Resolvedor que no lee nada: con `resolver=None`, trimesh crea uno en la carpeta del archivo (la de las entradas del
    trabajo) y un modelo podía leer otra entrada suya (D-249)."""

    def get(self, name):
        raise FileNotFoundError(name)

    def get_base(self):
        return ""

    def namespaced(self, namespace):
        return self

    def keys(self):
        return iter(())

    def write(self, name, data):
        raise PermissionError(name)


def _gltf_document(path: Path, ext: str) -> tuple[dict, bytes]:
    """(JSON, lo que va detrás en un GLB)."""
    raw, rest = path.read_bytes(), b""
    if ext == "glb":
        length, kind = struct.unpack("<II", raw[12:20]) if len(raw) >= 20 and raw[:4] == b"glTF" else (0, 0)
        if kind != GLB_JSON or 20 + length > len(raw):
            raise ToolError(ErrorCode.CORRUPT_FILE, "GLB no válido")
        raw, rest = raw[20:20 + length], raw[20 + length:]
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "glTF ilegible") from exc
    if not isinstance(doc, dict):
        raise ToolError(ErrorCode.CORRUPT_FILE, "glTF ilegible")
    return doc, rest


def check_gltf(doc: dict) -> None:
    """Un .gltf solo con búferes incrustados (data:): sus archivos .bin o imágenes de fuera no se han subido. Y sin
    comprimir con Draco o meshopt: trimesh no los descomprime y deja todos los vértices en cero sin fallar."""
    for buf in doc.get("buffers", []):
        uri = buf.get("uri", "") if isinstance(buf, dict) else ""
        if uri and not uri.startswith("data:"):
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "gltf_external")
    required = doc.get("extensionsRequired")
    if isinstance(required, list) and {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression"} & {str(x) for x in required}:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "gltf_compressed")


def linear_to_srgb(values: np.ndarray) -> np.ndarray:
    """De luz lineal (0 a 1) a sRGB (0 a 1). glTF, USD y OpenCascade guardan los colores en lineal; 3MF, OBJ, PLY y AMF, en
    sRGB: sin convertirlos, un naranja #FF6A13 se volvía rojo."""
    v = np.clip(np.asarray(values, dtype=np.float64), 0.0, 1.0)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.power(v, 1 / 2.4) - 0.055)


def srgb_to_linear(values: np.ndarray) -> np.ndarray:
    v = np.clip(np.asarray(values, dtype=np.float64), 0.0, 1.0)
    return np.where(v <= 0.04045, v / 12.92, np.power((v + 0.055) / 1.055, 2.4))


GLTF_INTEGERS = {5120: "<i1", 5121: "<u1", 5122: "<i2", 5123: "<u2"}


def _dequantize(doc: dict, rest: bytes) -> bytes:
    """Posiciones y coordenadas de textura guardadas en enteros normalizados (KHR_mesh_quantization: gltfpack, glTF
    Transform), a decimales al final del bloque binario. trimesh toma el entero tal cual y el modelo salía 32 767 veces
    mayor."""
    try:
        wanted = {index for mesh in doc.get("meshes", []) for prim in mesh.get("primitives", []) for name, index in prim.get("attributes", {}).items()
                  if name == "POSITION" or name.startswith("TEXCOORD_")}
        found = [a for a in (doc["accessors"][i] for i in sorted(wanted)) if a.get("normalized") and a.get("componentType") in GLTF_INTEGERS
                 and "bufferView" in a and "sparse" not in a]
        if not found or len(rest) < 8:
            return rest
        size = struct.unpack("<I", rest[:4])[0]
        blob = bytearray(rest[8:8 + size])
        for accessor in found:
            view = doc["bufferViews"][accessor["bufferView"]]
            kind, width, count = np.dtype(GLTF_INTEGERS[accessor["componentType"]]), int(accessor["type"][-1]), int(accessor["count"])
            stride = view.get("byteStride") or kind.itemsize * width
            start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
            values = np.ndarray((count, width), kind, bytes(blob[start:start + stride * count + kind.itemsize * width]), 0, (stride, kind.itemsize))
            blob += b"\0" * (-len(blob) % 4)
            doc["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": 4 * width * count})
            blob += np.maximum(values / float(np.iinfo(kind).max), -1.0).astype("<f4").tobytes()
            for key in ("byteOffset", "normalized", "min", "max"):
                accessor.pop(key, None)
            accessor.update(bufferView=len(doc["bufferViews"]) - 1, componentType=5126)
        blob += b"\0" * (-len(blob) % 4)
        doc["buffers"][0]["byteLength"] = len(blob)
        return struct.pack("<II", len(blob), GLB_BIN) + bytes(blob)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "glTF ilegible") from exc


def read_gltf(path: Path, ext: str) -> Model:
    import trimesh

    doc, rest = _gltf_document(path, ext)
    check_gltf(doc)
    if ext == "glb":
        rest = _dequantize(doc, rest)
    # trimesh redondea el color base a 8 bits: se le da ya en sRGB para que los tonos oscuros no pierdan precisión.
    for material in doc.get("materials", []) if isinstance(doc.get("materials"), list) else []:
        pbr = material.get("pbrMetallicRoughness") if isinstance(material, dict) else None
        factor = pbr.get("baseColorFactor") if isinstance(pbr, dict) else None
        if isinstance(factor, list) and len(factor) >= 3 and all(isinstance(x, (int, float)) for x in factor):
            pbr["baseColorFactor"] = [*linear_to_srgb(np.array(factor[:3])).tolist(), float(factor[3]) if len(factor) > 3 else 1.0]
    order = {str(node.get("name")): n for n, node in enumerate(doc.get("nodes", [])) if isinstance(node, dict)}
    raw = json.dumps(doc).encode()
    if ext == "glb":
        raw += b" " * (-len(raw) % 4)
        raw = struct.pack("<4sIIII", b"glTF", 2, 20 + len(raw) + len(rest), len(raw), GLB_JSON) + raw + rest
    del doc, rest
    try:
        scene = trimesh.load(file_obj=io.BytesIO(raw), file_type=ext, force="scene", resolver=_NoFiles(), process=False)
    except Exception as exc:  # noqa: BLE001 - trimesh lanza de todo con archivos rotos
        raise ToolError(ErrorCode.CORRUPT_FILE, f"{ext.upper()} ilegible") from exc
    del raw
    model = Model(parts=[], unit_mm=1000.0, up="y")  # glTF siempre en metros y con Y vertical
    owners: dict[object, int] = {}
    for node in scene.graph.nodes_geometry:
        transform, gname = scene.graph[node]
        geom = scene.geometry.get(gname)
        if geom is None or not hasattr(geom, "faces") or len(geom.faces) == 0:
            continue
        # Un objeto con varios materiales llega como una malla por material: es una sola pieza, y por separado quedan abiertas.
        several = bool((geom.metadata or {}).get("from_gltf_primitive"))
        parent = scene.graph.transforms.parents.get(node) if several else None
        vertices = (np.c_[np.asarray(geom.vertices, dtype=np.float64), np.ones(len(geom.vertices))] @ np.asarray(transform).T)[:, :3]
        faces = np.asarray(geom.faces, dtype=np.int64)
        if np.linalg.det(transform[:3, :3]) < 0:
            faces = faces[:, ::-1]
        piece = Part(str(parent if parent is not None else node), vertices, faces, _gltf_colors(geom, model.lost))
        if parent is not None and parent in owners:
            index = owners[parent]
            model.parts[index] = merged(Model([model.parts[index], piece]), piece.name).parts[0]
        else:
            owners[parent if parent is not None else node] = len(model.parts)
            model.parts.append(piece)
    if not model.parts:
        raise ToolError(ErrorCode.CORRUPT_FILE, "El archivo no tiene ninguna malla")
    model.parts.sort(key=lambda p: order.get(p.name, len(order)))  # en el orden del archivo
    if len(model.parts) == 1 and model.parts[0].name not in order:
        model.parts[0].name = path.stem  # sin nombre: trimesh le pone un número
    return model


def _gltf_colors(geom, lost: set[str]) -> np.ndarray | None:
    """Un color por cara: el color base del material (o su textura, muestreada en los vértices, y se avisa) por el color de
    los vértices (`COLOR_0`, en lineal). `None` si no dice ninguno."""
    n = len(geom.faces)
    visual = geom.visual
    base, vertex = None, None
    if visual.kind == "vertex":
        vertex = np.asarray(visual.vertex_colors, dtype=np.float64) / 255
    elif visual.kind == "texture":
        material = visual.material
        if getattr(material, "baseColorTexture", None) is not None:
            lost.add("textures")
            try:
                as_color = visual.to_color()
                base = np.asarray(as_color.face_colors, dtype=np.float64) / 255 if getattr(as_color, "defined", False) else None
            except Exception:  # noqa: BLE001 - textura rota: sin ella
                base = None
        elif getattr(material, "baseColorFactor", None) is not None:
            base = np.tile(np.asarray(material.baseColorFactor, dtype=np.float64).reshape(-1)[:4] / 255, (n, 1))
        raw = visual.vertex_attributes.get("color") if hasattr(visual, "vertex_attributes") else None
        if raw is not None and len(raw) == len(geom.vertices):
            raw = np.asarray(raw)
            vertex = raw.astype(np.float64) / (np.iinfo(raw.dtype).max if raw.dtype.kind == "u" else 1.0)
            vertex = np.c_[vertex[:, :3], vertex[:, 3] if vertex.shape[1] > 3 else np.ones(len(vertex))]
    if vertex is not None:
        light = vertex[geom.faces].mean(axis=1)
        if base is not None:
            light = np.c_[light[:, :3] * srgb_to_linear(base[:, :3]), light[:, 3] * base[:, 3]]
        base = np.c_[linear_to_srgb(light[:, :3]), light[:, 3]]
    return np.clip(np.round(base * 255), 0, 255).astype(np.uint8) if base is not None else None


def write_glb(model: Model, dst: Path) -> None:
    """GLB con un nodo y una malla por pieza y, dentro de ella, una primitiva por color con su material: así la pieza sigue
    siendo una y cerrada al volver a abrirla. Sin normales: los visores la pintan con caras planas."""
    from tools.mesh.formats import color_groups

    doc: dict = {"asset": {"version": "2.0", "generator": "Conversor 3D"}, "scene": 0, "scenes": [{"nodes": []}], "nodes": [], "meshes": [],
                 "materials": [], "accessors": [], "bufferViews": [], "buffers": [{"byteLength": 0}]}
    blocks: list[np.ndarray] = []
    materials: dict[object, int] = {}

    def store(array: np.ndarray, target: int, accessor: dict) -> int:
        at = doc["buffers"][0]["byteLength"]
        doc["bufferViews"].append({"buffer": 0, "byteOffset": at, "byteLength": array.nbytes, "target": target})
        doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, **accessor})
        doc["buffers"][0]["byteLength"] = at + array.nbytes  # float32 y uint32: siempre múltiplo de 4
        blocks.append(array)
        return len(doc["accessors"]) - 1

    def material(color: tuple[int, ...] | None) -> int:
        if color not in materials:
            # Sin «metallicFactor», glTF supone metal: una pieza sin color se veía casi negra en muchos visores.
            pbr: dict = {"metallicFactor": 0.0, "roughnessFactor": 0.8}
            entry: dict = {"pbrMetallicRoughness": pbr}
            if color is not None:
                pbr["baseColorFactor"] = [round(x, 6) for x in srgb_to_linear(np.array(color[:3]) / 255).tolist()] + [round(color[3] / 255, 6)]
                if color[3] < 255:
                    entry["alphaMode"] = "BLEND"
            materials[color] = len(doc["materials"])
            doc["materials"].append(entry)
        return materials[color]

    for part in model.parts:
        points = np.ascontiguousarray(part.vertices, dtype="<f4")
        position = store(points, 34962, {"componentType": 5126, "count": len(points), "type": "VEC3",
                                         "min": points.min(axis=0).tolist(), "max": points.max(axis=0).tolist()})
        primitives = []
        for color, idx in color_groups(part.colors, len(part.faces)):
            index = np.ascontiguousarray(part.faces[idx].reshape(-1), dtype="<u4")
            primitives.append({"attributes": {"POSITION": position}, "material": material(color),
                               "indices": store(index, 34963, {"componentType": 5125, "count": len(index), "type": "SCALAR"})})
        doc["scenes"][0]["nodes"].append(len(doc["nodes"]))
        doc["nodes"].append({"name": part.name, "mesh": len(doc["meshes"])})
        doc["meshes"].append({"name": part.name, "primitives": primitives})
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    size = doc["buffers"][0]["byteLength"]
    with open(dst, "wb") as out:
        out.write(struct.pack("<4sIIII", b"glTF", 2, 28 + len(text) + size, len(text), GLB_JSON) + text + struct.pack("<II", size, GLB_BIN))
        for block in blocks:
            out.write(block.tobytes())


# ——— FBX, DAE y 3DS con assimp ———

def _child_landlock(work: Path, settings) -> list[tuple[Path, str]]:
    read = {Path(sys.prefix), Path(sys.base_prefix), Path(__file__).parent, Path("/usr"), Path("/lib"), Path("/lib64"), Path("/etc")}
    read |= {Path(p) for p in sys.path if p and Path(p).is_dir() and "site-packages" in p}
    if settings.ENGINES_LIBRARY_PATH:
        read |= {Path(p) for p in settings.ENGINES_LIBRARY_PATH.split(":") if p}
    return [(work, "rw"), *((p, "rx") for p in sorted(read) if p.exists())]


def read_assimp_inline(path: Path, ext: str, max_triangles: int) -> Model:
    """assimp en el mismo proceso: solo dentro del hijo de las mallas, que ya está aislado y acotado (D-249)."""
    from tools.mesh import assimp_child

    npz = path.with_name("assimp.npz")
    code = assimp_child.main(str(path), str(npz), max_triangles)
    return _from_npz(npz, ext, code, max_triangles)


def _from_npz(npz: Path, ext: str, code: int, max_triangles: int) -> Model:
    if code == 3:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "mesh_triangles")
    if code == 4:
        raise ToolError(ErrorCode.CORRUPT_FILE, f"El {ext.upper()} no tiene ninguna malla")
    try:
        data = np.load(npz, allow_pickle=False)
        names = json.loads(str(data["names"]))
        meta = json.loads(str(data["meta"]))
        parts = []
        for i, name in enumerate(names):
            faces = data[f"f{i}"]
            color = data[f"c{i}"] if f"c{i}" in data.files else None
            colors = np.tile(color, (len(faces), 1)) if color is not None else None
            parts.append(Part(re.sub(r"[\x00-\x1f]", "", name) or f"objeto-{i + 1}", data[f"v{i}"].astype(np.float64), faces.astype(np.int64), colors))
        # assimp parte cada objeto por materiales: vuelve a ser una pieza, que por separado quedaba abierta.
        nodes = json.loads(str(data["nodes"]))
        groups: dict[int, list[Part]] = {}
        for node, part in zip(nodes, parts):
            groups.setdefault(node, []).append(part)
        parts = [merged(Model(group), group[0].name).parts[0] for group in groups.values()]
    except (OSError, KeyError, ValueError) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, f"{ext.upper()} ilegible") from exc
    unit_mm = None
    if ext == "dae":
        unit_mm = 1000.0  # assimp aplica <unit meter="…"> y deja metros
    elif ext == "fbx":
        unit_mm = float(meta.get("UnitScaleFactor") or 1.0) * 10.0  # centímetros por unidad
    model = Model(parts, unit_mm)
    # FBX con Z vertical (3ds Max): «UpAxis» = 2 (D-256); el resto de lo que lee assimp, Y vertical.
    model.up = "z" if ext == "fbx" and int(float(meta.get("UpAxis", 1) or 1)) == 2 else "y"
    return model


def read_assimp(ctx, path: Path, ext: str, max_triangles: int) -> Model:
    from tools.base import run_engine

    work = ctx.work / f"assimp-{path.stem[:20]}"
    work.mkdir(parents=True, exist_ok=True)
    src = work / f"modelo.{ext}"
    shutil.copyfile(path, src)
    env = {"LD_LIBRARY_PATH": ctx.settings.ENGINES_LIBRARY_PATH} if ctx.settings.ENGINES_LIBRARY_PATH else None
    child = Path(__file__).with_name("assimp_child.py")
    res = run_engine([sys.executable, "-I", str(child), src.name, "salida.npz", str(max_triangles)], cwd=work, timeout=300,
                     mem_mb=2048, extra_env=env, ok_codes=(0, 3, 4), max_file_mb=2048, landlock=_child_landlock(work, ctx.settings))
    return _from_npz(work / "salida.npz", ext, res.returncode, max_triangles)
