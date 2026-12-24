"""Calidad del resultado de las mallas con modelos como los que se descargan o exportan de verdad: OBJ de Blender con
normales, STL con −0,0 y triángulos aplastados, polígonos cóncavos, proyectos de Bambu Studio y PrusaSlicer con
modificadores, GLB con varios materiales, piezas huecas… Se miran las medidas, el volumen, las piezas y si queda cerrada."""
from __future__ import annotations

import json
import struct
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("trimesh")
pytest.importorskip("lib3mf")

import trimesh  # noqa: E402

from contexto import make_ctx, run  # noqa: E402,F401  (fixture)
from core.errors import ToolError  # noqa: E402

ORANGE = (255, 106, 19, 255)
LINEAR_ORANGE = (1.0, 0.14413, 0.00651)  # el mismo color en luz lineal, como lo guardan glTF, USD y STEP


def _model(path: Path, ext: str | None = None):
    from tools.mesh import formats

    return formats.load(Path(path), ext or Path(path).suffix.lstrip("."), 10**7)


def _mesh(part) -> trimesh.Trimesh:
    return trimesh.Trimesh(part.vertices, part.faces, process=False)


def _run(make_ctx, tool: str, src: Path, options: dict | None = None):  # noqa: F811
    return run(tool, make_ctx(tool, [src], options or {}))


def _one(make_ctx, tool: str, src: Path, options: dict | None = None):  # noqa: F811
    """El modelo que sale de una herramienta con un solo resultado, y su nota."""
    (out,) = _run(make_ctx, tool, src, options)
    return _model(out["path"]), out["note"]


def _colours(part) -> set:
    return {tuple(int(v) for v in row) for row in np.unique(part.colors, axis=0)}


def _stl(path: Path, triangles: np.ndarray) -> Path:
    data = np.zeros(len(triangles), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    data["v"] = triangles
    path.write_bytes(bytes(80) + struct.pack("<I", len(data)) + data.tobytes())
    return path


def _soup(mesh: trimesh.Trimesh) -> np.ndarray:
    return np.asarray(mesh.vertices)[np.asarray(mesh.faces)]


# ——— Leer: mallas que se abrían por las costuras ———

def test_stl_with_negative_zeros_is_closed(make_ctx, tmp_path):
    """Un cilindro escrito con −0,0 en unos triángulos y 0,0 en otros (OpenSCAD, CAD): los puntos no se unían."""
    triangles = _soup(trimesh.creation.cylinder(10, 20, sections=64)).astype(np.float32)
    triangles[np.abs(triangles) < 1e-6] = 0
    triangles[::2][triangles[::2] == 0] = -0.0
    src = _stl(tmp_path / "eje.stl", triangles)
    model, _ = _one(make_ctx, "stl-a-3mf", src)
    assert _mesh(model.parts[0]).is_watertight and len(model.parts[0].vertices) == 130
    assert model.parts[0].name == "eje"  # y no «original», el nombre del archivo temporal
    below, _ = _one(make_ctx, "cortar-modelo-3d", src, {"conservar": "debajo", "formato_salida": "3mf"})
    assert _mesh(below.parts[0]).is_watertight


def test_obj_with_normals_and_uvs_is_welded(make_ctx, tmp_path):
    """El cubo de Blender repite cada esquina con tres normales: salía con 24 vértices sueltos y abierto."""
    box = trimesh.creation.box((10, 20, 30))
    lines = ["# Blender 4.2.0", "mtllib cubo.mtl", "o Cubo"]
    lines += [f"v {x} {y} {z}" for x, y, z in box.vertices] + ["vt 0 0", "vt 1 0", "vt 1 1"]
    lines += [f"vn {x} {y} {z}" for x, y, z in box.face_normals] + ["usemtl Rojo"]
    lines += [f"f {a + 1}/1/{n} {b + 1}/2/{n} {c + 1}/3/{n}" for n, (a, b, c) in enumerate(box.faces, start=1)]
    src = tmp_path / "cubo.obj"
    src.write_text("\n".join(lines))
    model, note = _one(make_ctx, "obj-a-3mf", src)
    assert _mesh(model.parts[0]).is_watertight and len(model.parts[0].vertices) == 8 and model.parts[0].name == "Cubo"
    assert ".mtl" in note  # los colores estaban en otro archivo: se dice


def test_stl_with_flat_triangles_goes_to_3mf(make_ctx, tmp_path):
    """Un triángulo de área cero (muy común en Thingiverse) dejaba sin 3MF: la norma no admite dos vértices iguales."""
    triangles = _soup(trimesh.creation.box((10, 20, 30))).astype(np.float32)
    flat = np.array([[triangles[0][0], triangles[0][1], triangles[0][1]]], np.float32)
    model, _ = _one(make_ctx, "stl-a-3mf", _stl(tmp_path / "caja.stl", np.concatenate([triangles, flat])))
    assert _mesh(model.parts[0]).is_watertight and model.triangles == 12


L_SHAPE = [(0, 0), (30, 0), (30, 5), (5, 5), (5, 30), (0, 30)]  # una «L»: 275 mm²


def _l_prism():
    """(vértices, caras) de una L de 10 mm de alto con las tapas en un solo polígono cóncavo, que empieza por la esquina
    de dentro: así un abanico se sale de la figura."""
    ring = L_SHAPE[4:] + L_SHAPE[:4]
    n = len(ring)
    vertices = [(x, y, 0) for x, y in ring] + [(x, y, 10) for x, y in ring]
    faces = [list(range(n))[::-1], list(range(n, 2 * n))] + [[i, (i + 1) % n, (i + 1) % n + n, i + n] for i in range(n)]
    return vertices, faces


def _write_l(path: Path) -> Path:
    vertices, faces = _l_prism()
    ext = path.suffix[1:]
    points = "\n".join(" ".join(map(str, v)) for v in vertices)
    if ext == "obj":
        text = "\n".join([f"v {x} {y} {z}" for x, y, z in vertices] + ["f " + " ".join(str(i + 1) for i in f) for f in faces])
    elif ext == "off":
        text = f"OFF\n{len(vertices)} {len(faces)} 0\n{points}\n" + "\n".join(f"{len(f)} " + " ".join(map(str, f)) for f in faces) + "\n"
    elif ext == "ply":
        text = ("ply\nformat ascii 1.0\n" f"element vertex {len(vertices)}\nproperty float x\nproperty float y\nproperty float z\n"
                f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n{points}\n"
                + "\n".join(f"{len(f)} " + " ".join(map(str, f)) for f in faces) + "\n")
    elif ext == "wrl":
        text = ("#VRML V2.0 utf8\nShape { geometry IndexedFaceSet { convex FALSE coord Coordinate { point [ "
                + ", ".join(" ".join(map(str, v)) for v in vertices) + " ] } coordIndex [ "
                + ", ".join(", ".join(map(str, f)) + ", -1" for f in faces) + " ] } }")
    else:
        text = ('#usda 1.0\n(\n    metersPerUnit = 0.001\n    upAxis = "Z"\n)\n\ndef Mesh "L"\n{\n    int[] faceVertexCounts = '
                f"{[len(f) for f in faces]}\n    int[] faceVertexIndices = {[i for f in faces for i in f]}\n    point3f[] points = {vertices}\n}}\n")
    path.write_text(text)
    return path


@pytest.mark.parametrize("ext", ["obj", "off", "ply", "wrl", "usda"])
def test_concave_polygons_keep_their_shape(tmp_path, ext):
    """Las caras cóncavas se partían en abanico desde el primer vértice y los triángulos tapaban el hueco de la L."""
    if ext == "usda":
        pytest.importorskip("pxr")
    model = _model(_write_l(tmp_path / f"ele.{ext}"))
    mesh = _mesh(model.parts[0])
    perimeter = 120
    assert mesh.is_watertight and abs(mesh.area - (2 * 275 + perimeter * 10)) < 0.01


def test_binary_ply_with_triangles_and_quads_and_face_colours(tmp_path):
    """MeshLab y Blender mezclan triángulos y cuadriláteros: el archivo binario se daba por roto."""
    vertices = np.array([(x, y, z) for x in (0, 1) for y in (0, 2) for z in (0, 3)], dtype="<f4")
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4)]
    faces = [(f, (255, 0, 0)) for f in quads] + [((1, 5, 7), (0, 0, 255)), ((1, 7, 3), (0, 0, 255))]
    body = b"".join(struct.pack(f"<B{len(f)}i3B", len(f), *f, *c) for f, c in faces)
    path = tmp_path / "mixto.ply"
    path.write_bytes(b"ply\nformat binary_little_endian 1.0\nelement vertex 8\nproperty float x\nproperty float y\nproperty float z\n"
                     b"element face 7\nproperty list uchar int vertex_indices\nproperty uchar red\nproperty uchar green\nproperty uchar blue\n"
                     b"end_header\n" + vertices.tobytes() + body)
    part = _model(path).parts[0]
    assert _mesh(part).is_watertight and abs(_mesh(part).volume - 6) < 1e-6 and len(part.faces) == 12
    blue = part.vertices[part.faces[(part.colors[:, 2] == 255)]]
    assert len(blue) == 2 and np.allclose(blue[..., 2], 3)  # el color sigue en su cara, la de arriba


# ——— Laminadores: lo que no es la pieza ———

NS = ('xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
      'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06"')
XML = '<?xml version="1.0" encoding="UTF-8"?>\n'


def _box(size, at=(0, 0, 0)) -> trimesh.Trimesh:
    box = trimesh.creation.box(size)
    box.apply_translation(at)
    return box


def _mesh_xml(mesh, triangle: str = "") -> str:
    points = "".join(f'<vertex x="{x:g}" y="{y:g}" z="{z:g}"/>' for x, y, z in mesh.vertices)
    return f"<mesh><vertices>{points}</vertices><triangles>" + "".join(
        f'<triangle v1="{a}" v2="{b}" v3="{c}"{triangle}/>' for a, b, c in mesh.faces) + "</triangles></mesh>"


def _package(path: Path, files: dict[str, str]) -> Path:
    rel = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="{}" Id="r1" ' \
          'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                    '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        zf.writestr("_rels/.rels", XML + rel.format("/3D/3dmodel.model"))
        if "3D/Objects/object_1.model" in files:
            zf.writestr("3D/_rels/3dmodel.model.rels", XML + rel.format("/3D/Objects/object_1.model"))
        for name, text in files.items():
            zf.writestr(name, text)
    return path


def _bambu(path: Path, third: str = "modifier_part", paint: str = "") -> Path:
    """Un llavero de Bambu Studio: base, letras en otro color y un tercer volumen que no es pieza."""
    volumes = [(_box((40, 20, 3)), "normal_part", "Base", 1, 0), (_box((30, 10, 3)), "normal_part", "Letras.stl", 3, 3),
               (_box((4, 4, 60)), third, "Cubo", 0, 0)]
    parts = "".join(f'<component p:path="/3D/Objects/object_1.model" objectid="{n}" transform="1 0 0 0 1 0 0 0 1 0 0 {z}"/>'
                    for n, (*_, z) in enumerate(volumes, start=1))
    main = (f'{XML}<model unit="millimeter" {NS} requiredextensions="p"><metadata name="Application">BambuStudio-01.09.05.51</metadata>'
            f'<resources><object id="4" type="model"><components>{parts}</components></object></resources>'
            '<build><item objectid="4" transform="1 0 0 0 1 0 0 0 1 128 128 1.5" printable="1"/></build></model>')
    objects = "".join(f'<object id="{n}" type="{"model" if kind == "normal_part" else "other"}">{_mesh_xml(mesh, paint)}</object>'
                      for n, (mesh, kind, *_) in enumerate(volumes, start=1))
    settings = "".join(f'<part id="{n}" subtype="{kind}"><metadata key="name" value="{name}"/><metadata key="extruder" value="{ex}"/></part>'
                       for n, (_, kind, name, ex, _z) in enumerate(volumes, start=1))
    return _package(path, {
        "3D/3dmodel.model": main,
        "3D/Objects/object_1.model": f'{XML}<model unit="millimeter" {NS}><resources>{objects}</resources><build/></model>',
        "Metadata/model_settings.config": f'{XML}<config><object id="4"><metadata key="name" value="Llavero.step"/>'
                                          f'<metadata key="extruder" value="1"/>{settings}</object></config>',
        "Metadata/project_settings.config": json.dumps({"filament_colour": ["#FFFFFF", "#000000", "#FF6A13"]})})


def _prusa(path: Path) -> Path:
    """El mismo llavero de PrusaSlicer: una sola malla y los volúmenes, por rangos de triángulos, en su configuración."""
    mesh = trimesh.util.concatenate([_box((40, 20, 3), (0, 0, 1.5)), _box((30, 10, 3), (0, 0, 4.5)), _box((60, 60, 60))])
    volumes = [("ModelPart", "Base", 1, 0, 11), ("ModelPart", "Letras", 2, 12, 23), ("ParameterModifier", "Caja genérica", 0, 24, 35)]
    settings = "".join(f'<volume firstid="{a}" lastid="{b}"><metadata type="volume" key="name" value="{name}"/><metadata type="volume" '
                       f'key="volume_type" value="{kind}"/><metadata type="volume" key="extruder" value="{ex}"/></volume>'
                       for kind, name, ex, a, b in volumes)
    return _package(path, {
        "3D/3dmodel.model": f'{XML}<model unit="millimeter" {NS}><resources><object id="1" type="model">{_mesh_xml(mesh)}</object></resources>'
                            '<build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 125 105 0" printable="1"/></build></model>',
        "Metadata/Slic3r_PE_model.config": f'{XML}<config><object id="1" instances_count="1"><metadata type="object" key="name" '
                                           f'value="Llavero"/>{settings}</object></config>',
        "Metadata/Slic3r_PE.config": "; generated by PrusaSlicer 2.8.0\n\n; extruder_colour = \"\";#0000FF\n; filament_colour = #FF0000;#00FF00\n"})


def test_bambu_project_without_its_modifier(make_ctx, tmp_path):
    """El cubo modificador salía como parte de la pieza, sin nombres ni colores: el llavero medía 60 mm de alto."""
    src = _bambu(tmp_path / "llavero.3mf")
    model = _model(src)
    assert [p.name for p in model.parts] == ["Base", "Letras"]
    assert [_colours(p) for p in model.parts] == [{(255, 255, 255, 255)}, {ORANGE}]
    stl, note = _one(make_ctx, "3mf-a-stl", src)
    assert np.allclose(np.ptp(stl.parts[0].vertices, axis=0), (40, 20, 6)) and abs(_mesh(stl.parts[0]).volume - 3300) < 0.01
    assert "modificadores" in note


def test_bambu_negative_volume_is_a_hole(make_ctx, tmp_path):
    pytest.importorskip("manifold3d")
    model = _model(_bambu(tmp_path / "llavero.3mf", "negative_part"))
    assert abs(sum(_mesh(p).volume for p in model.parts) - (3300 - 4 * 4 * 6)) < 0.01 and "negative" not in model.lost
    assert all(_mesh(p).is_watertight for p in model.parts)


def test_bambu_painted_colours_are_mentioned(make_ctx, tmp_path):
    (out,) = _run(make_ctx, "convertir-modelo-3d", _bambu(tmp_path / "llavero.3mf", paint=' paint_color="8"'), {"formato": "glb"})
    assert "pintados" in out["note"]


def test_prusa_project_has_its_volumes_apart(tmp_path):
    model = _model(_prusa(tmp_path / "llavero.3mf"))
    assert [p.name for p in model.parts] == ["Base", "Letras"] and "modifiers" in model.lost
    assert [round(_mesh(p).volume) for p in model.parts] == [2400, 900]
    assert [_colours(p) for p in model.parts] == [{(255, 0, 0, 255)}, {(0, 0, 255, 255)}]  # sin color del extrusor, el del filamento


def test_cura_project_without_its_support_blocker(tmp_path):
    data = '<metadatagroup><metadata name="cura:{}" type="xs:string" preserve="true">True</metadata></metadatagroup>'
    objects = (f'<object id="1" type="model" name="Pieza">{data.format("drop_to_buildplate")}{_mesh_xml(_box((10, 10, 10)))}</object>'
               f'<object id="2" type="model" name="Bloqueador">{data.format("anti_overhang_mesh")}{_mesh_xml(_box((50, 50, 50)))}</object>')
    path = _package(tmp_path / "cura.3mf", {
        "3D/3dmodel.model": f'{XML}<model unit="millimeter" {NS} xmlns:cura="http://software.ultimaker.com/xml/cura/3mf/2015/10"><resources>{objects}'
                            '</resources><build><item objectid="1"/><item objectid="2"/></build></model>'})
    model = _model(path)
    assert [p.name for p in model.parts] == ["Pieza"] and "modifiers" in model.lost


def test_prusa_amf_without_its_modifier(tmp_path):
    vertices = _box((10, 10, 10)).vertices.tolist() + _box((50, 50, 50)).vertices.tolist()
    faces = _box((10, 10, 10)).faces
    points = "".join(f"<vertex><coordinates><x>{x}</x><y>{y}</y><z>{z}</z></coordinates></vertex>" for x, y, z in vertices)
    volume = lambda k, extra: "<volume>" + extra + "".join(  # noqa: E731
        f"<triangle><v1>{a + k}</v1><v2>{b + k}</v2><v3>{c + k}</v3></triangle>" for a, b, c in faces) + "</volume>"
    path = tmp_path / "pieza.amf"
    path.write_text(f'{XML}<amf unit="millimeter"><object id="0"><metadata type="slic3r.extruder">1</metadata><metadata type="name">Soporte'
                    f'</metadata><mesh><vertices>{points}</vertices>' + volume(0, '<metadata type="slic3r.volume_type">ModelPart</metadata>')
                    + volume(8, '<metadata type="slic3r.modifier">1</metadata><metadata type="slic3r.volume_type">ParameterModifier</metadata>')
                    + "</mesh></object></amf>")
    model = _model(path)
    assert [p.name for p in model.parts] == ["Soporte"] and round(_mesh(model.parts[0]).volume) == 1000 and "modifiers" in model.lost


# ——— GLB, USD y COLLADA ———

def _glb(path: Path, doc: dict, blob: bytes) -> Path:
    doc = {"asset": {"version": "2.0"}, "scene": 0, "buffers": [{"byteLength": len(blob)}], **doc}
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(blob)) + struct.pack("<II", len(text), 0x4E4F534A) + text
                     + struct.pack("<II", len(blob), 0x004E4942) + blob)
    return path


def _blender_glb(path: Path) -> Path:
    """Un cubo de 20 mm con dos materiales: dos primitivas, cada triángulo con sus vértices."""
    triangles = (_soup(_box((0.02, 0.02, 0.02)))).astype("<f4")
    blob = triangles.tobytes() + np.arange(18, dtype="<u2").tobytes()
    size = triangles.nbytes // 2
    bounds = {"min": [-0.01] * 3, "max": [0.01] * 3}
    return _glb(path, {
        "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "Cubo"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": k}, "indices": 2, "material": k} for k in (0, 1)]}],
        "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [*LINEAR_ORANGE, 1.0]}},
                      {"pbrMetallicRoughness": {"baseColorFactor": [0.0, 0.0, 1.0, 1.0]}}],
        "accessors": [{"bufferView": k, "componentType": 5126, "count": 18, "type": "VEC3", **bounds} for k in (0, 1)]
                     + [{"bufferView": 2, "componentType": 5123, "count": 18, "type": "SCALAR"}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": size}, {"buffer": 0, "byteOffset": size, "byteLength": size},
                        {"buffer": 0, "byteOffset": 2 * size, "byteLength": 36}]}, blob)


def test_glb_with_two_materials_is_one_closed_part_with_true_colours(make_ctx, tmp_path):
    """Cada material salía como una pieza abierta, y los colores, oscurecidos: glTF los guarda en luz lineal."""
    model, note = _one(make_ctx, "convertir-modelo-3d", _blender_glb(tmp_path / "cubo.glb"), {"formato": "3mf"})
    (part,) = model.parts
    assert part.name == "Cubo" and _mesh(part).is_watertight and abs(_mesh(part).volume - 8000) < 0.1
    assert _colours(part) == {ORANGE, (0, 0, 255, 255)}


def test_written_glb_has_linear_colours_and_one_node_per_part(make_ctx, tmp_path):
    from tools.mesh import formats

    box = _box((10, 10, 10))
    part = formats.Part("Tapa", box.vertices, box.faces, np.tile(np.array(ORANGE, np.uint8), (12, 1)))
    src = tmp_path / "tapa.3mf"
    formats.write_3mf(formats.Model([part]), src, "mm")
    (out,) = _run(make_ctx, "convertir-modelo-3d", src, {"formato": "glb"})
    raw = Path(out["path"]).read_bytes()
    doc = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
    assert np.allclose(doc["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"], [*LINEAR_ORANGE, 1], atol=1e-3)
    assert [n["name"] for n in doc["nodes"] if "mesh" in n] == ["Tapa"]
    assert _colours(_model(out["path"]).parts[0]) == {ORANGE}  # ida y vuelta


def test_quantized_glb_keeps_its_size(tmp_path):
    """gltfpack y glTF Transform guardan enteros normalizados: se tomaban tal cual, 32 767 veces mayores."""
    box = _box((2, 2, 2))
    corners = np.c_[np.round(box.vertices * 32767), np.zeros(8)].astype("<i2")
    blob = corners.tobytes() + box.faces.astype("<u2").tobytes()
    path = _glb(tmp_path / "cuantizado.glb", {
        "extensionsUsed": ["KHR_mesh_quantization"], "extensionsRequired": ["KHR_mesh_quantization"],
        "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "scale": [0.01, 0.02, 0.03]}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [{"bufferView": 0, "componentType": 5122, "normalized": True, "count": 8, "type": "VEC3", "min": [-32767] * 3, "max": [32767] * 3},
                      {"bufferView": 1, "componentType": 5123, "count": 36, "type": "SCALAR"}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 64, "byteStride": 8}, {"buffer": 0, "byteOffset": 64, "byteLength": 72}]}, blob)
    model = _model(path)
    assert np.allclose(np.ptp(model.parts[0].vertices, axis=0), (0.02, 0.04, 0.06), atol=1e-6)


def test_draco_glb_says_what_to_do(make_ctx, tmp_path):
    src = _glb(tmp_path / "draco.glb", {"extensionsUsed": ["KHR_draco_mesh_compression"], "extensionsRequired": ["KHR_draco_mesh_compression"],
                                        "scenes": [{"nodes": []}]}, bytes(4))
    with pytest.raises(ToolError) as err:
        _run(make_ctx, "glb-a-stl", src)
    assert err.value.detail == "gltf_compressed"


def test_usd_material_colour(tmp_path):
    """Blender y Reality Converter ponen el color en el material, no en `displayColor`, y en luz lineal."""
    pytest.importorskip("pxr")
    box = _box((3, 2, 1))
    path = tmp_path / "caja.usda"
    path.write_text(f"""#usda 1.0
(
    metersPerUnit = 0.01
    upAxis = "Y"
)
def Mesh "Caja" (
    prepend apiSchemas = ["MaterialBindingAPI"]
)
{{
    rel material:binding = </Mat>
    int[] faceVertexCounts = {[3] * 12}
    int[] faceVertexIndices = {box.faces.reshape(-1).tolist()}
    point3f[] points = {[tuple(v) for v in box.vertices.tolist()]}
}}
def Material "Mat"
{{
    token outputs:surface.connect = </Mat/S.outputs:surface>
    def Shader "S"
    {{
        uniform token info:id = "UsdPreviewSurface"
        color3f inputs:diffuseColor = {LINEAR_ORANGE}
        token outputs:surface
    }}
}}
""")
    assert _colours(_model(path).parts[0]) == {ORANGE}


def test_collada_object_with_two_materials_is_one_part(make_ctx, tmp_path):
    pytest.importorskip("pyassimp")
    box = _box((2, 4, 6))
    half = lambda faces, mat: (f'<triangles material="{mat}" count="{len(faces)}"><input semantic="VERTEX" source="#V" offset="0"/><p>'  # noqa: E731
                               + " ".join(map(str, faces.reshape(-1))) + "</p></triangles>")
    path = tmp_path / "cubo.dae"
    path.write_text(f"""{XML}<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">
<asset><unit name="millimeter" meter="0.001"/><up_axis>Z_UP</up_axis></asset>
<library_effects>{"".join(f'<effect id="{n}-fx"><profile_COMMON><technique sid="common"><lambert><diffuse><color>{c} 1</color></diffuse></lambert></technique></profile_COMMON></effect>' for n, c in (("R", "1 0 0"), ("A", "0 0 1")))}</library_effects>
<library_materials>{"".join(f'<material id="{n}-mat" name="{n}"><instance_effect url="#{n}-fx"/></material>' for n in "RA")}</library_materials>
<library_geometries><geometry id="G" name="Cube"><mesh><source id="P"><float_array id="PA" count="24">{" ".join(map(str, box.vertices.reshape(-1)))}</float_array>
<technique_common><accessor source="#PA" count="8" stride="3"><param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/></accessor></technique_common></source>
<vertices id="V"><input semantic="POSITION" source="#P"/></vertices>{half(box.faces[:6], "R")}{half(box.faces[6:], "A")}</mesh></geometry></library_geometries>
<library_visual_scenes><visual_scene id="S"><node id="Cubo" name="Cubo"><instance_geometry url="#G"><bind_material><technique_common>
<instance_material symbol="R" target="#R-mat"/><instance_material symbol="A" target="#A-mat"/></technique_common></bind_material></instance_geometry></node></visual_scene></library_visual_scenes>
<scene><instance_visual_scene url="#S"/></scene></COLLADA>""")
    model, _ = _one(make_ctx, "convertir-modelo-3d", path, {"formato": "3mf"})
    (part,) = model.parts
    assert _mesh(part).is_watertight and np.allclose(np.ptp(part.vertices, axis=0), (2, 4, 6)) and len(_colours(part)) == 2


# ——— reparar, separar, cortar y analizar ———

def _hollow() -> np.ndarray:
    """Un cubo de 20 mm con una cavidad de 16 mm dentro (pieza hueca para resina)."""
    inner = _soup(_box((16, 16, 16)))[:, ::-1]
    return np.concatenate([_soup(_box((20, 20, 20))), inner])


def test_repair_keeps_a_hollow_model_hollow(make_ctx, tmp_path):
    """La unión de piezas solapadas rellenaba la cavidad: 3904 mm³ de resina pasaban a 8000."""
    model, _ = _one(make_ctx, "reparar-stl", _stl(tmp_path / "hueco.stl", _hollow()))
    assert abs(_mesh(model.parts[0]).volume - (8000 - 4096)) < 1


def test_repair_closes_big_holes(make_ctx, tmp_path):
    """Solo se cerraban huecos de tres o cuatro lados: un tubo sin tapas seguía abierto."""
    tube = trimesh.creation.cylinder(10, 20, sections=64)
    side = _soup(tube)[np.abs(tube.face_normals[:, 2]) < 0.5]
    model, note = _one(make_ctx, "reparar-stl", _stl(tmp_path / "tubo.stl", side))
    assert _mesh(model.parts[0]).is_watertight and abs(_mesh(model.parts[0]).volume - tube.volume) < 0.1
    assert "2 huecos cerrados" in note


def test_repair_does_not_lose_open_parts(make_ctx, tmp_path):
    """Con dos cajas solapadas y una lámina abierta, la unión tiraba la lámina."""
    sphere = trimesh.creation.icosphere(2, 5)
    sphere.apply_translation((40, 0, 0))
    open_sphere = np.delete(_soup(sphere), slice(0, 40), axis=0)
    triangles = np.concatenate([_soup(_box((10, 10, 10))), _soup(_box((10, 10, 10), (5, 0, 0))), open_sphere])
    model, _ = _one(make_ctx, "reparar-stl", _stl(tmp_path / "tres.stl", triangles))
    assert model.parts[0].vertices[:, 0].max() > 44.9
    assert _mesh(model.parts[0]).volume > 1500 + 400


def test_repair_keeps_a_simple_part_next_to_a_detailed_one(make_ctx, tmp_path):
    """La peana de una figura es una caja de 12 triángulos: menos del 1 % de la figura, y se quitaba por «suelta»."""
    figure = trimesh.creation.icosphere(4, 10)
    figure.apply_translation((0, 0, 20))
    src = _stl(tmp_path / "figura.stl", np.concatenate([_soup(figure), _soup(_box((25, 25, 4)))]))
    model, note = _one(make_ctx, "reparar-stl", src)
    assert abs(_mesh(model.parts[0]).volume - (figure.volume + 2500)) < 1 and "sueltas" not in note


def test_repair_keeps_the_parts_of_a_3mf(make_ctx, tmp_path):
    from tools.mesh import formats

    src = tmp_path / "piezas.3mf"
    a, b = _box((10, 10, 10)), _box((5, 5, 5), (30, 0, 0))
    formats.write_3mf(formats.Model([formats.Part("Caja", a.vertices, a.faces), formats.Part("Tapa", b.vertices, b.faces)]), src, "mm")
    model, _ = _one(make_ctx, "reparar-stl", src, {"formato_salida": "3mf"})
    assert [p.name for p in model.parts] == ["Caja", "Tapa"]


def test_separate_keeps_the_cavity_with_its_body(make_ctx, tmp_path):
    """Una pieza hueca salía como dos: el cubo macizo y la cavidad del revés."""
    triangles = np.concatenate([_hollow(), _soup(_box((5, 5, 5), (30, 0, 0)))])
    out = _run(make_ctx, "separar-piezas", _stl(tmp_path / "dos.stl", triangles))
    path = Path(out[0]["path"])
    folder = tmp_path / "piezas"
    with zipfile.ZipFile(path) as zf:
        zf.extractall(folder)
    volumes = sorted(round(sum(_mesh(p).volume for p in _model(f).parts)) for f in folder.rglob("*.stl"))
    assert volumes == [125, 3904]


def test_separate_two_boxes_that_share_a_face(make_ctx, tmp_path):
    """Dos cajas pegadas por una cara son dos cuerpos cerrados, aunque compartan los puntos de la unión."""
    triangles = np.concatenate([_soup(_box((10, 10, 10))), _soup(_box((10, 10, 10), (10, 0, 0)))])
    (out,) = _run(make_ctx, "separar-piezas", _stl(tmp_path / "pegadas.stl", triangles))
    assert "2 piezas separadas" in out["note"]


def test_cut_an_open_mesh(make_ctx, tmp_path):
    """Una malla con un agujero se daba por rota: ahora se corta sin tapar y se dice."""
    triangles = np.delete(_soup(trimesh.creation.icosphere(3, 10)), 0, axis=0)
    out = _run(make_ctx, "cortar-modelo-3d", _stl(tmp_path / "bola.stl", triangles), {"conservar": "debajo"})
    assert "sin tapar" in out[0]["note"]
    assert abs(_model(out[0]["path"]).parts[0].vertices[:, 2].max()) < 1e-3


def test_cutting_an_open_mesh_does_not_need_shapely(monkeypatch):
    """La imagen de mesh no lo lleva, y `slice_mesh_plane` de trimesh lo importa aunque no tape el corte."""
    from tools.mesh.formats import Part
    from tools.mesh.operaciones import _cut_part

    def needs_shapely(*_a, **_k):
        raise ModuleNotFoundError("No module named 'shapely'")

    monkeypatch.setattr(trimesh.intersections, "slice_mesh_plane", needs_shapely)
    ball = trimesh.creation.icosphere(3, 10)
    below, above, capped = _cut_part(Part("bola", np.asarray(ball.vertices), np.asarray(ball.faces)[1:], None), 2, 0.0)
    assert not capped and below[0][below[1]][:, :, 2].max() < 1e-9 and above[0][above[1]][:, :, 2].min() > -1e-9


def test_analyse_an_open_mesh_points_to_repair(make_ctx, tmp_path):
    triangles = _soup(_box((10, 10, 10)))[1:]
    (out,) = _run(make_ctx, "analizar-stl", _stl(tmp_path / "abierta.stl", triangles))
    assert "Reparar STL" in out["note"] and "no se han podido cerrar" not in out["note"]


def test_x3d_with_its_standard_doctype(tmp_path):
    """La norma X3D pone un DOCTYPE público en la cabecera: se rechazaba como si declarase entidades."""
    path = tmp_path / "caja.x3d"
    doctype = '<!DOCTYPE X3D PUBLIC "ISO//Web3D//DTD X3D 3.0//EN" "http://www.web3d.org/specifications/x3d-3.0.dtd"{}>'
    body = ('<X3D version="3.0"><Scene><Shape><IndexedFaceSet coordIndex="0 1 3 2 -1 4 6 7 5 -1 0 4 5 1 -1 2 3 7 6 -1 0 2 6 4 -1 1 5 7 3 -1">'
            '<Coordinate point="0 0 0 0 0 1 0 2 0 0 2 1 3 0 0 3 0 1 3 2 0 3 2 1"/></IndexedFaceSet></Shape></Scene></X3D>')
    path.write_text(XML + doctype.format("") + body)
    assert abs(_mesh(_model(path).parts[0]).volume - 6) < 1e-6
    path.write_text(XML + doctype.format(' [<!ENTITY a "b">]') + body)
    with pytest.raises(ToolError):
        _model(path)


# ——— Crear: SVG, DXF, logo, imagen y texto ———

def _svg(body: str, head: str = "") -> bytes:
    return (head + '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100mm" height="50mm" '
            f'viewBox="0 0 100 50">{body}</svg>').encode()


RECT = '<rect width="10" height="10"/>'


def _svg_boxes(data: bytes) -> tuple[list, set]:
    """La caja de cada contorno, en milímetros y con la Y hacia abajo como en el dibujo, y lo que no se extruye."""
    from tools.mesh.generadores import svg_shapes

    skipped: set[str] = set()
    contours, _groups = svg_shapes(data, skipped)
    return [[round(float(v), 2) + 0.0 for v in (c[:, 0].min(), -c[:, 1].max(), c[:, 0].max(), -c[:, 1].min())] for c in contours], skipped


def test_svg_with_doctype(make_ctx, tmp_path):
    """Illustrator, Inkscape y CorelDRAW ponen un DOCTYPE, y el primero, entidades con sus espacios de nombres."""
    src = tmp_path / "logo.svg"
    src.write_bytes(_svg(RECT, XML + '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n'))
    model, _ = _one(make_ctx, "svg-a-stl", src, {"altura_mm": 2})
    assert np.allclose(np.ptp(model.parts[0].vertices, axis=0), (10, 10, 2), atol=1e-3)
    illustrator = ('<!DOCTYPE svg [<!ENTITY ns_ai "http://ns.adobe.com/AdobeIllustrator/10.0/">]>\n<svg xmlns:i="&ns_ai;" '
                   'xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96"><i:pgf>eJzs</i:pgf><rect width="96" height="96"/></svg>')
    assert _svg_boxes(illustrator.encode())[0] == [[0, 0, 25.4, 25.4]]


@pytest.mark.parametrize("dtd", ['<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">', '<!ENTITY b SYSTEM "file:///etc/hostname">'])
def test_svg_with_nested_or_external_entities_is_refused(dtd):
    with pytest.raises(ToolError) as err:
        _svg_boxes(_svg(f"<text>&b;</text>{RECT}", f"<!DOCTYPE svg [{dtd}]>"))
    assert err.value.detail == "xml_entities"


@pytest.mark.parametrize("extra", [
    '<mask id="m"><rect width="100" height="50" fill="#fff"/></mask>', '<defs><marker id="m"><path d="M0 0h20v20z"/></marker></defs>',
    '<rect width="50" height="50" visibility="hidden"/>', '<rect width="50" height="50" fill="transparent"/>',
    '<rect width="50" height="50" fill-opacity="0"/>', '<g style="opacity:0"><rect width="50" height="50"/></g>',
    '<symbol id="s"><rect width="50" height="50"/></symbol>'])
def test_svg_invisible_shapes_are_not_extruded(extra):
    """Máscaras, puntas de flecha y formas transparentes salían como sólidos encima del dibujo."""
    assert _svg_boxes(_svg(extra + RECT)) == ([[0, 0, 10, 10]], set())


def test_svg_symbols_and_inner_svgs_keep_place_and_scale():
    """Un icono de una hoja de símbolos salía en la esquina y a su tamaño, sin contar con su `viewBox`."""
    symbol = f'<symbol id="s" viewBox="0 0 10 10">{RECT}</symbol>'
    assert _svg_boxes(_svg(symbol + '<use href="#s" x="20" width="20" height="20"/>'))[0] == [[20, 0, 40, 20]]
    assert _svg_boxes(_svg(symbol + '<use xlink:href="#s" transform="translate(5 5)" x="20" width="40" height="20"/>'))[0] == [[35, 5, 55, 25]]
    inner = f'<g transform="translate(20 0)"><svg x="5" y="5" width="20" height="20" viewBox="0 0 10 10">{RECT}</svg></g>'
    assert _svg_boxes(_svg(inner))[0] == [[25, 5, 45, 25]]


def test_svg_says_when_text_and_strokes_are_left_out(make_ctx, tmp_path):
    src = tmp_path / "cartel.svg"
    src.write_bytes(_svg(RECT + '<text x="1" y="5">Hola</text><path d="M0 0h50" fill="none" stroke="#000"/>'))
    _, note = _one(make_ctx, "svg-a-stl", src)
    assert "texto del SVG no se ha extruido" in note and "trazo y sin relleno" in note


def _dxf(tmp_path: Path, draw) -> Path:
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    draw(doc.modelspace())
    path = tmp_path / "plano.dxf"
    doc.saveas(path)
    return path


SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]


def test_dxf_outline_drawn_twice(make_ctx, tmp_path):
    """Los contornos repetidos en el mismo sitio se anulaban entre sí y el círculo desaparecía."""
    def draw(space):
        for x in (0, 0, 20):
            space.add_circle((x, 0), 5)
        for _ in range(2):
            for a, b in zip(SQUARE, SQUARE[1:] + SQUARE[:1]):
                space.add_line((a[0], a[1] + 20), (b[0], b[1] + 20))
    model, _ = _one(make_ctx, "dxf-a-stl", _dxf(tmp_path, draw), {"altura_mm": 1})
    assert abs(_mesh(model.parts[0]).volume - (2 * np.pi * 25 + 100)) < 1.5


def test_dxf_ends_that_almost_meet(make_ctx, tmp_path):
    """Con tres decimales, los extremos de las líneas no coinciden del todo: no salía ninguna forma."""
    def draw(space):
        for a, b in zip(SQUARE, SQUARE[1:] + SQUARE[:1]):
            space.add_line((a[0] + 0.001, a[1]), (b[0], b[1] - 0.001))
        space.add_line((30, 0), (40, 0))
    model, note = _one(make_ctx, "dxf-a-stl", _dxf(tmp_path, draw), {"altura_mm": 1})
    assert abs(_mesh(model.parts[0]).volume - 100) < 0.1 and "Una línea" in note


def _logo(tmp_path: Path, colour: tuple) -> Path:
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (400, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((100, 50, 300, 250), fill=(*colour, 255))
    draw.ellipse((150, 100, 250, 200), fill=(0, 0, 0, 0))
    path = tmp_path / "logo.png"
    img.save(path)
    return path


@pytest.mark.parametrize("colour,invert", [((0, 0, 0), False), ((255, 255, 255), False), ((255, 230, 0), False), ((255, 255, 255), True)])
def test_transparent_logo_of_any_colour_has_the_width_asked_for(make_ctx, tmp_path, colour, invert):
    """Un logo blanco o amarillo sobre fondo transparente no daba nada (o, invertido, un rectángulo), y los 60 mm pedidos
    eran los de la imagen con sus márgenes: el logo salía de 30."""
    model, _ = _one(make_ctx, "logo-a-stl", _logo(tmp_path, colour), {"ancho_mm": 60, "altura_mm": 2, "invertir": invert})
    part = model.parts[0]
    assert np.allclose(np.ptp(part.vertices, axis=0), (60, 60, 2), atol=0.01)
    assert abs(_mesh(part).volume - 2 * np.pi * (30**2 - 15**2)) / 4241 < 0.02 and _mesh(part).is_watertight


def test_image_levels_are_closed_even_with_noise(make_ctx, tmp_path):
    """Dos zonas que se tocan solo por la esquina de un píxel daban aristas con cuatro caras: el laminador avisaba de una
    malla mala. Y un nivel con una sola mota tumbaba toda la imagen."""
    from PIL import Image

    y, x = np.mgrid[0:150, 0:200]
    noise = np.random.default_rng(1).normal(0, 12, (150, 200))
    Image.fromarray((128 + 100 * np.sin(x / 23) * np.cos(y / 31) + noise).clip(0, 255).astype(np.uint8)).save(tmp_path / "foto.png")
    model, _ = _one(make_ctx, "imagen-a-stl", tmp_path / "foto.png")
    assert _mesh(model.parts[0]).is_watertight
    speck = np.full((100, 100), 255, np.uint8)
    speck[20:80, 20:80] = 120
    speck[50, 50] = 0
    Image.fromarray(speck).save(tmp_path / "mota.png")
    model, _ = _one(make_ctx, "imagen-a-stl", tmp_path / "mota.png")
    assert _mesh(model.parts[0]).is_watertight


def test_text_height_is_the_one_of_the_capitals(make_ctx):
    """Con 20 mm pedidos, la «H» medía 20,8."""
    (out,) = run("texto-a-stl", make_ctx("texto-a-stl", [], {"texto": "HI", "tamano_mm": 20}))
    assert abs(np.ptp(_model(out["path"]).parts[0].vertices[:, 1]) - 20) < 0.01


def test_text_copied_from_a_mac(make_ctx):
    """En un Mac, «ñ» puede ser «n» y una tilde suelta: la tilde salía a su lado."""
    whole, loose = (run("texto-a-stl", make_ctx("texto-a-stl", [], {"texto": text}))[0] for text in ("ñá", "n\u0303a\u0301"))
    a, b = _model(whole["path"]).parts[0], _model(loose["path"]).parts[0]
    assert np.allclose(np.ptp(a.vertices, axis=0), np.ptp(b.vertices, axis=0)) and len(a.faces) == len(b.faces)


def _fbx(path: Path, mesh: trimesh.Trimesh, up: int = 1, front: tuple[int, int] = (2, 1), scale: str = "1,1,1") -> Path:
    """Un FBX de texto en milímetros: `up` es el eje vertical (1, Y; 2, Z) y `front`, el frontal con su signo."""
    numbers = {"UpAxis": up, "UpAxisSign": 1, "FrontAxis": front[0], "FrontAxisSign": front[1], "CoordAxis": 0, "CoordAxisSign": 1}
    settings = "".join(f'P: "{k}", "int", "Integer", "",{v}\n' for k, v in numbers.items())
    vertices = ",".join(f"{v:g}" for v in mesh.vertices.ravel())
    faces = ",".join(f"{a},{b},{-c - 1}" for a, b, c in mesh.faces)
    path.write_text(f"""; FBX 7.4.0 project file
FBXHeaderExtension:  {{
FBXHeaderVersion: 1003
FBXVersion: 7400
}}
GlobalSettings:  {{
Version: 1000
Properties70:  {{
{settings}P: "UnitScaleFactor", "double", "Number", "",0.1
}}
}}
Objects:  {{
Geometry: 1000, "Geometry::Caja", "Mesh" {{
Vertices: *{len(mesh.vertices) * 3} {{
a: {vertices}
}}
PolygonVertexIndex: *{len(mesh.faces) * 3} {{
a: {faces}
}}
GeometryVersion: 124
}}
Model: 2000, "Model::Caja", "Mesh" {{
Version: 232
Properties70:  {{
P: "Lcl Scaling", "Lcl Scaling", "", "A",{scale}
}}
}}
}}
Connections:  {{
C: "OO",2000,0
C: "OO",1000,2000
}}
""")
    return path


def test_fbx_from_3ds_max_stands_up(make_ctx, tmp_path):
    """assimp 5.4 ya gira los FBX de Z vertical a su Y vertical: tomarlos otra vez como Z los dejaba tumbados."""
    src = _fbx(tmp_path / "max.fbx", _box((10, 20, 30), at=(5, 10, 15)), up=2, front=(1, -1))
    pytest.importorskip("pyassimp")
    model, _note = _one(make_ctx, "fbx-a-stl", src)
    assert np.allclose(np.ptp(model.parts[0].vertices, axis=0), [10, 20, 30], atol=1e-3)
    assert np.allclose(model.parts[0].vertices.min(axis=0), 0, atol=1e-3)


def test_fbx_mirrored_object_keeps_its_faces_outwards(make_ctx, tmp_path):
    src = _fbx(tmp_path / "espejo.fbx", _box((10, 20, 30)), scale="-1,1,1")
    pytest.importorskip("pyassimp")
    model, _note = _one(make_ctx, "fbx-a-stl", src)
    assert _mesh(model.parts[0]).volume == pytest.approx(6000, rel=1e-4)


def _bomb(root: str, body: str, encoding: str) -> bytes:
    """Entidades anidadas que ocuparían 9 GB, con el DOCTYPE escondido detrás de 70 KB de comentario."""
    entities = "".join(f'<!ENTITY a{i} "{f"&a{i - 1};" * 10}">' for i in range(1, 10))
    text = f'<?xml version="1.0" encoding="{encoding}"?><!--{"x" * 70_000}--><!DOCTYPE {root} [<!ENTITY a0 "lollollol">{entities}]>{body}'
    return text.encode(encoding)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
@pytest.mark.parametrize("body", ['<svg xmlns="http://www.w3.org/2000/svg"><text>&a9;</text></svg>', '<svg xmlns="http://www.w3.org/2000/svg" id="&a9;"/>'])
def test_nested_entities_never_expand(tmp_path, body, encoding):
    from tools.mesh.escena import parse_x3d
    from tools.mesh.svg import parse

    with pytest.raises(ToolError):
        parse(_bomb("svg", body, encoding))
    path = tmp_path / "a.x3d"
    path.write_bytes(_bomb("X3D", body.replace("svg", "X3D"), encoding))
    with pytest.raises(ToolError):
        parse_x3d(path)


def test_slicer_colours_with_a_file_full_of_blank_lines():
    from tools.mesh.laminadores import _prusa_colors

    blank = b"\n" * 300_000 + b" " * 300_000
    started = time.monotonic()
    assert _prusa_colors(blank + b"\n; extruder_colour = #FF0000;#00FF00 \n;filament_colour=#0000FF\r\n") == [(255, 0, 0, 255), (0, 255, 0, 255)]
    assert time.monotonic() - started < 2
