"""F7-A (7.18, D-244): conversiones de mallas STL, OBJ, PLY y 3MF con trimesh y lib3mf. Se comprueba la geometría (número
de caras, volumen y caja), las unidades y la escala, los colores en 3MF, PLY y OBJ con MTL, las piezas, el límite de
triángulos del plan antes de cargar el archivo y que un OBJ no puede leer archivos del disco con `mtllib`."""
from __future__ import annotations

import io
import math
import os
import shutil
import zipfile
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("trimesh")
pytest.importorskip("lib3mf")

import trimesh  # noqa: E402

from core.errors import ToolError  # noqa: E402
from contexto import make_ctx, run  # noqa: E402,F401  (fixture)


def _box(tmp_path: Path, name: str = "caja.stl", ascii: bool = False) -> Path:
    mesh = trimesh.creation.box((10, 20, 30))
    path = tmp_path / name
    data = mesh.export(file_type="stl_ascii" if ascii else "stl")
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    return path


def _two_parts_3mf(tmp_path: Path, unit: str = "mm", colors: bool = True) -> Path:
    from tools.mesh import formats

    box = trimesh.creation.box((10, 10, 10))
    ball = trimesh.creation.icosphere(2, 4)
    ball.apply_translation((20, 0, 0))
    parts = [formats.Part("cubo", box.vertices, box.faces, np.tile([255, 0, 0, 255], (len(box.faces), 1)).astype(np.uint8) if colors else None),
             formats.Part("bola", ball.vertices, ball.faces, np.tile([0, 0, 255, 255], (len(ball.faces), 1)).astype(np.uint8) if colors else None)]
    path = tmp_path / "piezas.3mf"
    formats.write_3mf(formats.Model(parts), path, unit)
    return path


def _load(path: Path) -> trimesh.Trimesh:
    return trimesh.load(path, force="mesh")


def test_stl_to_3mf_and_back_keeps_geometry_and_units(make_ctx, tmp_path):
    src = _box(tmp_path)
    out = run("stl-a-3mf", make_ctx("stl-a-3mf", [src], {"unidades_destino": "cm"}))
    assert out[0]["name"] == "caja.3mf" and "milímetros → centímetros" in out[0]["note"] and "se ha tomado como milímetros" in out[0]["note"]
    from tools.mesh import formats

    model = formats.load(Path(out[0]["path"]), "3mf", 10**6)
    assert model.unit_mm == 10.0 and model.triangles == 12
    extent = model.parts[0].vertices.max(0) - model.parts[0].vertices.min(0)
    assert np.allclose(extent, (1, 2, 3))  # 10 × 20 × 30 mm en centímetros
    back = run("3mf-a-stl", make_ctx("3mf-a-stl", [Path(out[0]["path"])], {"unidades_destino": "mm"}))
    mesh = _load(Path(back[0]["path"]))
    assert np.allclose(mesh.extents, (10, 20, 30)) and abs(mesh.volume - 6000) < 1e-3


def test_3mf_colors_go_to_ply_and_obj_but_not_stl(make_ctx, tmp_path):
    src = _two_parts_3mf(tmp_path)
    out = run("3mf-a-stl", make_ctx("3mf-a-stl", [src]))
    assert "no guarda colores" in out[0]["note"] and "2 piezas" not in out[0]["note"]
    assert len(_load(Path(out[0]["path"])).faces) == 12 + 320
    out = run("3mf-a-obj", make_ctx("3mf-a-obj", [src]))
    assert out[0]["name"] == "piezas-obj.zip" and "2 piezas" in out[0]["note"]
    with zipfile.ZipFile(out[0]["path"]) as zf:
        obj = zf.read("piezas.obj").decode()
        mtl = zf.read("piezas.mtl").decode()
    assert "mtllib piezas.mtl" in obj and obj.count("\no ") == 2 and "Kd 1.0000 0.0000 0.0000" in mtl and "Kd 0.0000 0.0000 1.0000" in mtl
    # El 3MF de vuelta conserva los colores.
    from tools.mesh import formats

    model = formats.load(src, "3mf", 10**6)
    assert [p.name for p in model.parts] == ["cubo", "bola"] and tuple(model.parts[0].colors[0]) == (255, 0, 0, 255)


def test_stl_to_ply_and_obj_and_ascii_to_binary(make_ctx, tmp_path):
    src = _box(tmp_path, "texto.stl", ascii=True)
    out = run("stl-ascii-a-binario", make_ctx("stl-ascii-a-binario", [src]))
    path = Path(out[0]["path"])
    from tools.mesh.recuento import stl_is_binary

    assert stl_is_binary(path) and path.stat().st_size == 84 + 50 * 12 and path.stat().st_size < src.stat().st_size
    out = run("stl-a-ply", make_ctx("stl-a-ply", [path]))
    assert abs(_load(Path(out[0]["path"])).volume - 6000) < 1e-3
    out = run("stl-a-obj", make_ctx("stl-a-obj", [path], {"escala": 2}))
    assert out[0]["name"] == "texto.obj" and "escala × 2" in out[0]["note"]
    assert abs(_load(Path(out[0]["path"])).volume - 48000) < 1e-2
    out = run("obj-a-stl", make_ctx("obj-a-stl", [Path(out[0]["path"])], {"stl": "ascii"}))
    assert Path(out[0]["path"]).read_bytes().startswith(b"solid")


def test_separate_and_merge_parts(make_ctx, tmp_path):
    src = _two_parts_3mf(tmp_path, colors=False)
    out = run("3mf-a-stl", make_ctx("3mf-a-stl", [src], {"piezas": "separar"}))
    assert out[0]["name"] == "piezas-piezas.zip"
    with zipfile.ZipFile(out[0]["path"]) as zf:
        assert sorted(zf.namelist()) == ["piezas-01-cubo.stl", "piezas-02-bola.stl"]
    out = run("3mf-a-obj", make_ctx("3mf-a-obj", [src], {"piezas": "fusionar"}))
    assert Path(out[0]["path"]).read_text().count("\no ") == 1


def test_triangle_limit_before_loading(make_ctx, tmp_path):
    from tools.mesh.recuento import count_triangles

    big = trimesh.creation.icosphere(subdivisions=5)  # 20 480 caras
    stl = tmp_path / "bola.stl"
    stl.write_bytes(big.export(file_type="stl"))
    ascii = tmp_path / "bola-texto.stl"
    ascii.write_text(big.export(file_type="stl_ascii"))
    obj = tmp_path / "bola.obj"
    obj.write_text(big.export(file_type="obj"))
    ply = tmp_path / "bola.ply"
    ply.write_bytes(big.export(file_type="ply"))
    for path, ext in ((stl, "stl"), (ascii, "stl"), (obj, "obj"), (ply, "ply")):
        assert count_triangles(path, ext) == 20480, ext
    ctx = make_ctx("stl-a-3mf", [stl])
    ctx.plan = ctx.plan.model_copy(update={"mesh_triangles": 20000})
    with pytest.raises(ToolError) as err:
        run("stl-a-3mf", ctx)
    assert err.value.code == "LIMIT_EXCEEDED"


def test_obj_cannot_read_files_from_disk(make_ctx, tmp_path):
    secret = tmp_path / "secreto.mtl"
    secret.write_text("newmtl filtrado\nKd 1 0 0\nmap_Kd /etc/hostname\n")
    obj = tmp_path / "ataque.obj"
    obj.write_text(f"mtllib {secret}\nmtllib ../../../../etc/passwd\nusemtl filtrado\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    out = run("obj-a-3mf", make_ctx("obj-a-3mf", [obj]))
    from tools.mesh import formats

    model = formats.load(Path(out[0]["path"]), "3mf", 10)
    assert model.triangles == 1 and not model.has_colors  # el MTL de fuera no se ha leído


def test_corrupt_inputs_are_tool_errors(make_ctx, tmp_path):
    bad = tmp_path / "roto.3mf"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("3D/3dmodel.model", "<model><resources><object")
    with pytest.raises(ToolError):
        run("3mf-a-stl", make_ctx("3mf-a-stl", [bad]))
    empty = tmp_path / "vacio.obj"
    empty.write_text("# nada\n")
    with pytest.raises(ToolError):
        run("obj-a-stl", make_ctx("obj-a-stl", [empty]))


def test_detection_of_mesh_files(tmp_path):
    from core.filetype import detect, matches

    stl = _box(tmp_path)
    assert detect(stl, ".stl").ext == "stl"
    assert matches(detect(_box(tmp_path, "t.stl", ascii=True), ".stl"), ".stl", ("stl",))
    tmf = _two_parts_3mf(tmp_path)
    assert detect(tmf, ".3mf").ext == "3mf"
    ply = tmp_path / "a.ply"
    ply.write_bytes(trimesh.creation.box().export(file_type="ply"))
    assert detect(ply, ".ply").ext == "ply"
    assert not matches(detect(stl, ".stl"), ".3mf", ("3mf",))


def test_api_precheck_rejects_too_many_triangles_before_queueing(tmp_path):
    from core.errors import AppError
    from core.plans import load_plans_file
    from core.registry import load_precheck, load_registry
    from core.settings import get_settings

    spec = load_registry().require("stl-a-3mf")
    check = load_precheck(spec)
    assert check is not None
    plan = load_plans_file(get_settings().PLANS_FILE)["free"].model_copy(update={"mesh_triangles": 100})
    stl = _box(tmp_path)  # 12 triángulos: pasa
    check(get_settings(), plan, "user", {}, [stl])
    big = tmp_path / "bola.stl"
    big.write_bytes(trimesh.creation.icosphere(subdivisions=3).export(file_type="stl"))  # 1280
    with pytest.raises(AppError) as err:
        check(get_settings(), plan, "user", {}, [big])
    assert err.value.status == 413
    tmf = _two_parts_3mf(tmp_path)
    with pytest.raises(AppError):
        check(get_settings(), plan, "user", {}, [tmf])


def test_lib3mf_does_not_change_the_process_locale(tmp_path):
    import locale

    before = locale.getencoding()
    _two_parts_3mf(tmp_path)
    from tools.mesh import formats

    formats.load(tmp_path / "piezas.3mf", "3mf", 10**6)
    assert locale.getencoding() == before


# ——— F7-B (D-248): AMF, GLB, glTF, FBX, DAE y 3DS ———

_TOOLS_PATH = str(Path(__file__).resolve().parents[1] / "packages" / "tools")


def _assimp_export(tmp_path: Path, mesh: trimesh.Trimesh, fmt: str, ext: str) -> Path:
    """Muestra creada con el propio assimp en un subproceso (necesita libassimp; si no está, la prueba se salta). La imagen
    worker-mesh lo lleva solo con los lectores, sin los escritores: ahí se usa la caja ya hecha con esta función (D-376)."""
    import os
    import subprocess
    import sys

    from core.settings import get_settings

    src = tmp_path / "base.obj"
    mesh.export(src)
    out = tmp_path / f"modelo.{ext}"
    env = {**os.environ, "LD_LIBRARY_PATH": get_settings().ENGINES_LIBRARY_PATH or os.environ.get("LD_LIBRARY_PATH", ""),
           "PYTHONPATH": _TOOLS_PATH}
    code = ("import sys\nfrom tools.mesh.assimp_child import load_pyassimp\npyassimp = load_pyassimp()\n"
            "with pyassimp.load(sys.argv[1]) as s:\n    pyassimp.export(s, sys.argv[2], file_type=sys.argv[3])\n")
    res = subprocess.run([sys.executable, "-c", code, str(src), str(out), fmt], env=env, capture_output=True)
    ready = Path(__file__).parent / "fixtures" / f"caja.{ext}"
    if b"Could not import file" in res.stderr and ready.exists() and np.allclose(mesh.extents, (10, 20, 30)):
        return Path(shutil.copyfile(ready, out))
    if res.returncode or not out.exists():
        # En la CI (que instala libassimp5) no se salta: así se escondió que pyassimp no cargaba en Python 3.12 (D-269).
        (pytest.fail if os.environ.get("CI") else pytest.skip)("assimp no disponible: " + res.stderr.decode()[-200:])
    return out


def test_pyassimp_loads_without_distutils():
    """D-269: pyassimp 5.2.5 importa `distutils.sysconfig`, que Python 3.12 ya no trae (las imágenes no llevan setuptools).
    Sin el buscador de setuptools que lo simula, `load_pyassimp` tiene que cargarlo igual."""
    import subprocess
    import sys

    code = ("import sys, importlib.util\n"
            "sys.meta_path = [f for f in sys.meta_path if type(f).__module__ != '_distutils_hack']\n"
            "sys.modules.pop('distutils', None)\n"
            "assert importlib.util.find_spec('distutils') is None\n"
            "from tools.mesh.assimp_child import load_pyassimp\n"
            "print(load_pyassimp().__name__)\n")
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "PYTHONPATH": _TOOLS_PATH})
    if "AssimpError" in res.stderr and not os.environ.get("CI"):
        pytest.skip("sin libassimp")
    assert res.returncode == 0 and res.stdout.strip() == "pyassimp", res.stderr[-1500:]


def test_amf_roundtrip_with_units_colors_and_instances(make_ctx, tmp_path):
    src = _two_parts_3mf(tmp_path)
    out = run("3mf-a-stl", make_ctx("3mf-a-stl", [src]))  # solo para tener un STL de referencia
    stl = Path(out[0]["path"])
    amf_out = run("stl-a-amf", make_ctx("stl-a-amf", [stl], {"unidades_destino": "in"}))
    amf = Path(amf_out[0]["path"])
    assert amf.name == "piezas.amf" and zipfile.is_zipfile(amf)
    from tools.mesh import extra

    model = extra.read_amf(amf, 10**6)
    assert model.unit_mm == 25.4 and model.triangles == 332
    back = run("amf-a-stl", make_ctx("amf-a-stl", [amf]))
    assert abs(_load(Path(back[0]["path"])).volume - _load(stl).volume) < 1e-2
    # AMF a mano: material con color, constelación con dos instancias desplazadas y unidad en pulgadas.
    xml = ('<?xml version="1.0"?><amf unit="inch"><material id="7"><color><r>1</r><g>0</g><b>0</b></color></material>'
           '<object id="1"><mesh><vertices>' + "".join(f"<vertex><coordinates><x>{x}</x><y>{y}</y><z>{z}</z></coordinates></vertex>"
                                                     for x, y, z in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)))
           + '</vertices><volume materialid="7"><triangle><v1>0</v1><v2>2</v2><v3>1</v3></triangle><triangle><v1>0</v1><v2>1</v2><v3>3</v3></triangle>'
           '<triangle><v1>0</v1><v2>3</v2><v3>2</v3></triangle><triangle><v1>1</v1><v2>2</v2><v3>3</v3></triangle></volume></mesh></object>'
           '<constellation id="2"><instance objectid="1"><deltax>0</deltax></instance><instance objectid="1"><deltax>5</deltax><rz>90</rz></instance></constellation></amf>')
    hand = tmp_path / "mano.amf"
    hand.write_text(xml)
    model = extra.read_amf(hand, 100)
    assert len(model.parts) == 2 and model.triangles == 8 and tuple(model.parts[0].colors[0]) == (255, 0, 0, 255)
    assert np.allclose(model.parts[1].vertices[1], (5, 1, 0))  # (1, 0, 0) girado 90° en Z y desplazado 5
    out = run("amf-a-3mf", make_ctx("amf-a-3mf", [hand], {"unidades_destino": "mm"}))
    from tools.mesh import formats

    tmf = formats.load(Path(out[0]["path"]), "3mf", 100)
    assert np.isclose(tmf.parts[1].vertices[:, 0].max(), 5 * 25.4) and tmf.has_colors


def test_glb_is_y_up_in_metres_and_keeps_colours(make_ctx, tmp_path):
    src = _two_parts_3mf(tmp_path)
    stl = Path(run("3mf-a-stl", make_ctx("3mf-a-stl", [src]))[0]["path"])
    out = run("stl-a-glb", make_ctx("stl-a-glb", [stl]))
    glb = Path(out[0]["path"])
    assert glb.read_bytes()[:4] == b"glTF" and "Y vertical de glTF" in out[0]["note"] and "milímetros → metros" in out[0]["note"]
    scene = trimesh.load(glb)
    # Cubo de 10 mm en el origen y bola de radio 4 en x = 20: de −5 a 24 mm, en metros; Z vertical pasa a Y.
    assert np.allclose(scene.extents, (0.029, 0.01, 0.01), atol=1e-4)
    # De vuelta a STL: milímetros y Z vertical otra vez, con la misma caja.
    back = run("glb-a-stl", make_ctx("glb-a-stl", [glb]))
    assert np.allclose(_load(Path(back[0]["path"])).extents, _load(stl).extents, atol=1e-3)
    # Colores: un material por color.
    from tools.mesh import extra, formats

    model = formats.load(src, "3mf", 10**6)
    extra.write_glb(model, tmp_path / "c.glb")
    again = formats.load(tmp_path / "c.glb", "glb", 10**6)
    assert again.has_colors and {tuple(c) for p in again.parts for c in np.unique(p.colors, axis=0)} >= {(255, 0, 0, 255), (0, 0, 255, 255)}


def test_gltf_needs_embedded_buffers(make_ctx, tmp_path):
    import base64
    import json

    from tools.mesh.recuento import count_triangles

    box = trimesh.creation.box((1, 2, 3))
    files = box.export(file_type="gltf")
    doc = json.loads(files["model.gltf"])
    external = tmp_path / "fuera.gltf"
    external.write_text(json.dumps(doc))
    with pytest.raises(ToolError) as err:
        run("gltf-a-stl", make_ctx("gltf-a-stl", [external]))
    assert err.value.detail == "gltf_external"
    for buf in doc["buffers"]:
        buf["uri"] = "data:application/octet-stream;base64," + base64.b64encode(files[buf["uri"]]).decode()
    embedded = tmp_path / "dentro.gltf"
    embedded.write_text(json.dumps(doc))
    assert count_triangles(embedded, "gltf") == 12
    out = run("gltf-a-stl", make_ctx("gltf-a-stl", [embedded]))
    assert np.allclose(sorted(_load(Path(out[0]["path"])).extents), [1000, 2000, 3000])  # metros a milímetros


@pytest.mark.parametrize("fmt,ext,tool", [("fbx", "fbx", "fbx-a-stl"), ("collada", "dae", "dae-a-stl"), ("3ds", "3ds", "3ds-a-stl"),
                                          ("fbx", "fbx", "fbx-a-obj")])
def test_assimp_formats_in_a_sandboxed_child(make_ctx, tmp_path, fmt, ext, tool):
    box = trimesh.creation.box((10, 20, 30))
    src = _assimp_export(tmp_path, box, fmt, ext)
    out = run(tool, make_ctx(tool, [src], {"conservar_ejes": True, "unidades_origen": "mm"}))
    mesh = _load(Path(out[0]["path"]))
    assert len(mesh.faces) == 12
    extents = sorted(np.round(mesh.extents, 3))
    assert extents == [10, 20, 30] or extents == [0.01, 0.02, 0.03] or ext == "3ds"


def test_assimp_child_limit_and_crash_isolation(make_ctx, tmp_path):
    src = _assimp_export(tmp_path, trimesh.creation.box((10, 20, 30)), "collada", "dae")
    ctx = make_ctx("dae-a-stl", [src])
    ctx.plan = ctx.plan.model_copy(update={"mesh_triangles": 10})
    with pytest.raises(ToolError) as err:
        run("dae-a-stl", ctx)
    assert err.value.code == "LIMIT_EXCEEDED"
    junk = tmp_path / "basura.fbx"
    junk.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00" + b"\xff" * 4000)
    with pytest.raises(ToolError):
        run("fbx-a-stl", make_ctx("fbx-a-stl", [junk]))


def test_detection_of_f7b_files(tmp_path):
    from core.filetype import detect

    glb = tmp_path / "a.glb"
    glb.write_bytes(trimesh.creation.box().export(file_type="glb"))
    assert detect(glb, ".glb").ext == "glb"
    fbx = tmp_path / "a.fbx"
    fbx.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00" + b"\x00" * 100)
    assert detect(fbx, ".fbx").ext == "fbx"
    amf = tmp_path / "z.amf"
    with zipfile.ZipFile(amf, "w") as zf:
        zf.writestr("z.amf", "<amf/>")
    assert detect(amf, ".amf").ext == "amf"


# ——— D-249: correcciones de la revisión de F7-A ———

def _3mf_instances(tmp_path: Path, items: int, mirror: bool = False) -> Path:
    import lib3mf

    from tools.mesh import formats

    w = lib3mf.get_wrapper()
    model = w.CreateModel()
    box = trimesh.creation.box((10, 10, 10))
    mesh = model.AddMeshObject()
    mesh.SetGeometry([lib3mf.Position((lib3mf.ctypes.c_float * 3)(*v)) for v in box.vertices.astype(np.float32)],
                     [lib3mf.Triangle((lib3mf.ctypes.c_uint32 * 3)(*f)) for f in box.faces.astype(np.uint32)])
    for i in range(items):
        t = w.GetIdentityTransform()
        if mirror:
            t.Fields[0][0] = -1.0
        t.Fields[3][0] = 20.0 * i
        model.AddBuildItem(mesh, t)
    path = tmp_path / f"instancias-{items}.3mf"
    with formats.keep_locale():
        model.QueryWriter("3mf").WriteToFile(str(path))
    return path


def test_3mf_instances_count_before_copying(tmp_path):
    from tools.mesh import formats

    many = _3mf_instances(tmp_path, 50)  # 12 triángulos × 50 elementos
    with pytest.raises(ToolError) as err:
        formats.load(many, "3mf", 500)
    assert err.value.code == "LIMIT_EXCEEDED"
    assert formats.load(many, "3mf", 600).triangles == 600


def test_mirrored_3mf_keeps_outward_faces(tmp_path):
    from tools.mesh import formats

    model = formats.load(_3mf_instances(tmp_path, 1, mirror=True), "3mf", 100)
    part = model.parts[0]
    assert trimesh.Trimesh(part.vertices, part.faces, process=False).volume > 0


def test_counts_that_used_to_be_bypassed(tmp_path):
    from tools.mesh.recuento import count_triangles

    ply = tmp_path / "trampa.ply"
    ply.write_bytes(b"ply\nformat ascii 1.0\ncomment element face 1\nelement vertex 3000\nproperty float x\nproperty float y\n"
                    b"property float z\nelement face 2000\nproperty list uchar int vertex_indices\nend_header\n")
    assert count_triangles(ply, "ply") == 2000
    stl = tmp_path / "MAYUS.stl"
    stl.write_text("SOLID A\n" + "FACET NORMAL 0 0 1\n OUTER LOOP\n" + "  VERTEX 0 0 0\n  VERTEX 1 0 0\n  VERTEX 0 1 0\n ENDLOOP\nENDFACET\n" * 7)
    assert count_triangles(stl, "stl") == 7
    obj = tmp_path / "vertices.obj"
    obj.write_text("v 0 0 0\n" * 3000 + "f 1 2 3\n")
    assert count_triangles(obj, "obj") == 1000


def test_memory_blowup_kills_the_child_not_the_worker(make_ctx, tmp_path, monkeypatch):
    big = tmp_path / "bola.stl"
    big.write_bytes(trimesh.creation.icosphere(subdivisions=7).export(file_type="stl"))
    ctx = make_ctx("stl-a-3mf", [big])
    monkeypatch.setattr(ctx.settings, "MESH_MEMORY_MB", 90)
    with pytest.raises(ToolError) as err:
        run("stl-a-3mf", ctx)
    assert err.value.code in ("LIMIT_EXCEEDED", "ENGINE_FAILED")


def test_obj_material_next_to_it_is_not_read(tmp_path):
    from tools.mesh import formats

    (tmp_path / "mat.mtl").write_text("newmtl rojo\nKd 1 0 0\n")
    obj = tmp_path / "ataque.obj"
    obj.write_text("mtllib mat.mtl\nusemtl rojo\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    model = formats.load(obj, "obj", 100)
    assert not model.has_colors and "mtl" in model.lost  # y la nota lo dice


def test_obj_palette_keeps_alpha_and_uncoloured_parts_are_grey(tmp_path):
    from tools.mesh import formats

    box = trimesh.creation.box()
    rng = np.random.default_rng(1)
    colors = np.c_[rng.integers(0, 255, (len(box.faces), 3)), np.full(len(box.faces), 255)].astype(np.uint8)
    colors = np.repeat(colors, 30, axis=0)[: len(box.faces)]
    many = trimesh.creation.icosphere(4)
    many_colors = np.c_[rng.integers(0, 255, (len(many.faces), 3)), np.full(len(many.faces), 255)].astype(np.uint8)
    model = formats.Model([formats.Part("color", many.vertices, many.faces, many_colors), formats.Part("liso", box.vertices, box.faces)])
    mtl = formats.write_obj(model, tmp_path / "a.obj", "a.mtl")
    assert "d 0.9412" not in mtl and mtl.count("newmtl") <= 217
    text = (tmp_path / "a.obj").read_text()
    assert text.split("\no liso\n", 1)[1].split("\nf ", 1)[0].endswith("usemtl sin_color")


# ——— F7-C (D-250): VRML, X3D, USDZ, OFF y convertir-modelo-3d ———

VRML = b"""#VRML V2.0 utf8
# pieza con DEF/USE, Transform y color por cara
DEF Caja Transform { translation 10 0 0 rotation 0 0 1 1.5708 children [
  Shape { appearance Appearance { material Material { diffuseColor 1 0 0 } }
    geometry IndexedFaceSet { coord Coordinate { point [ 0 0 0, 1 0 0, 1 1 0, 0 1 0 ] }
      coordIndex [ 0 1 2 3 -1 ] colorPerVertex FALSE color Color { color [ 0 0 1 ] } } } ] }
Transform { translation 0 5 0 children [ USE Caja ] }
"""


def test_vrml_def_use_transforms_and_colours(make_ctx, tmp_path):
    from tools.mesh import escena

    wrl = tmp_path / "escena.wrl"
    wrl.write_bytes(VRML)
    model = escena.read_scene(wrl, "wrl", 100)
    assert model.triangles == 4 and len(model.parts) == 2 and model.up == "y"
    assert tuple(model.parts[0].colors[0]) == (0, 0, 255, 255)  # el color por cara gana al del material
    assert np.allclose(model.parts[0].vertices[1], (10, 1, 0), atol=1e-4)  # (1, 0, 0) girado 90° en Z y desplazado
    assert np.allclose(model.parts[1].vertices[1], (10, 6, 0), atol=1e-4)
    with pytest.raises(ToolError):
        escena.read_scene(wrl, "wrl", 3)  # USE cuenta sus triángulos otra vez
    out = run("wrl-a-stl", make_ctx("wrl-a-stl", [wrl]))
    assert len(_load(Path(out[0]["path"])).faces) == 4 and "Z vertical" in out[0]["note"]


def test_x3d_and_vrml_writers_roundtrip(make_ctx, tmp_path):
    from tools.mesh import escena

    src = _two_parts_3mf(tmp_path)
    stl = Path(run("3mf-a-stl", make_ctx("3mf-a-stl", [src]))[0]["path"])
    for tool, ext in (("stl-a-x3d", "x3d"), ("stl-a-wrl", "wrl")):
        out = Path(run(tool, make_ctx(tool, [stl]))[0]["path"])
        assert out.suffix == f".{ext}"
        back = escena.read_scene(out, ext, 10**6)
        assert back.triangles == 332
    model = formats_load(src)
    escena.write_x3d(model, tmp_path / "c.x3d")
    again = escena.read_scene(tmp_path / "c.x3d", "x3d", 10**6)
    assert again.has_colors and {tuple(c) for c in np.unique(np.vstack([p.colors for p in again.parts]), axis=0)} == {(255, 0, 0, 255), (0, 0, 255, 255)}


def formats_load(path: Path):
    from tools.mesh import formats

    return formats.load(path, path.suffix.lstrip("."), 10**6)


def test_stl_sources_do_not_offer_parts():
    # Un STL siempre se lee como una sola pieza: «Piezas» no hacía nada en stl-a-* (D-284). Las demás entradas la conservan,
    # y los Z→Y (USDZ, VRML, X3D) ofrecen conservar los ejes, como GLB.
    from core.registry import load_registry

    registry = load_registry()
    for spec in registry.specs:
        if spec.impl == "tools.mesh.convert:run" and spec.inputs == ("stl",):
            assert "piezas" not in spec.options.model_fields, spec.slug_es
    for slug in ("obj-a-3mf", "3mf-a-stl", "obj-a-usdz", "convertir-modelo-3d"):
        assert "piezas" in registry.get(slug).options.model_fields, slug
    for slug in ("stl-a-usdz", "obj-a-usdz", "stl-a-wrl", "stl-a-x3d", "stl-a-glb"):
        assert "conservar_ejes" in registry.get(slug).options.model_fields, slug


def test_usdz_for_augmented_reality(make_ctx, tmp_path):
    pytest.importorskip("pxr")
    from tools.mesh import usd

    src = _two_parts_3mf(tmp_path, colors=False)
    obj = Path(run("3mf-a-obj", make_ctx("3mf-a-obj", [src], {"piezas": "fusionar"}))[0]["path"])
    assert obj.suffix == ".obj"
    out = run("obj-a-usdz", make_ctx("obj-a-usdz", [obj], {"unidades_destino": "m"}))
    usdz = Path(out[0]["path"])
    assert usdz.suffix == ".usdz" and zipfile.is_zipfile(usdz)
    with zipfile.ZipFile(usdz) as zf:
        assert zf.infolist()[0].filename.endswith(".usdc") and zf.infolist()[0].compress_type == zipfile.ZIP_STORED
    model = usd.read_usd(usdz, 10**6)
    assert model.unit_mm == 1000.0 and model.up == "y" and model.triangles == 332
    colored = tmp_path / "color.usdz"
    usd.write_usdz(formats_load(_two_parts_3mf(tmp_path)), colored, "mm")
    assert usd.read_usd(colored, 10**6).has_colors
    extents = np.ptp(np.vstack([p.vertices for p in model.parts]), axis=0)
    assert np.isclose(extents.max(), 0.029, atol=1e-3)  # 29 mm en metros
    # Un OBJ que ya trae Y vertical (el de Blender) no se tumba si se conservan los ejes, como en GLB.
    turned = run("obj-a-usdz", make_ctx("obj-a-usdz", [obj], {"unidades_destino": "m"}))[0]["note"]
    kept_out = run("obj-a-usdz", make_ctx("obj-a-usdz", [obj], {"unidades_destino": "m", "conservar_ejes": True}))[0]
    assert "Y vertical" in turned and "Y vertical" not in (kept_out["note"] or "")
    kept = usd.read_usd(Path(kept_out["path"]), 10**6)
    src_extents = np.ptp(np.vstack([p.vertices for p in formats_load(obj).parts]), axis=0) / 1000
    assert kept.up == "y" and np.allclose(np.ptp(np.vstack([p.vertices for p in kept.parts]), axis=0), src_extents, atol=1e-6)


@pytest.mark.parametrize("fmt", ["stl", "obj", "3mf", "ply", "off", "amf", "glb", "x3d", "wrl", "usdz"])
def test_convert_any_model_to_every_output(make_ctx, tmp_path, fmt):
    if fmt == "usdz":
        pytest.importorskip("pxr")
    src = _box(tmp_path)
    out = run("convertir-modelo-3d", make_ctx("convertir-modelo-3d", [src], {"formato": fmt}))
    assert out[0]["name"].endswith(f".{fmt}") or out[0]["name"].endswith(".zip")
    back = run("convertir-modelo-3d", make_ctx("convertir-modelo-3d", [Path(out[0]["path"])], {"formato": "stl"})) if fmt != "obj" or out[0]["name"].endswith(".obj") else None
    if back:
        mesh = _load(Path(back[0]["path"]))
        assert len(mesh.faces) == 12 and np.allclose(sorted(mesh.extents), [10, 20, 30], atol=1e-3)


def test_detection_of_f7c_files(tmp_path):
    from core.filetype import detect, matches

    wrl = tmp_path / "a.wrl"
    wrl.write_bytes(VRML)
    assert matches(detect(wrl, ".wrl"), ".wrl", ("wrl",))
    off = tmp_path / "a.off"
    off.write_text("OFF\n3 1 0\n0 0 0\n1 0 0\n0 1 0\n3 0 1 2\n")
    assert matches(detect(off, ".off"), ".off", ("off",))


# ——— F7-F (D-253): reparar, reducir, escalar, unidades, cortar, separar, unir y analizar ———

def _broken(tmp_path: Path) -> Path:
    box = trimesh.creation.box((10, 10, 10))
    faces = box.faces[1:]  # un hueco (falta un triángulo)
    faces = np.vstack([faces, faces[:1], [[0, 0, 1]]])  # una cara repetida y una degenerada
    loose = trimesh.creation.box((0.1, 0.1, 0.1))
    loose.apply_translation((50, 0, 0))
    mesh = trimesh.util.concatenate([trimesh.Trimesh(box.vertices, faces, process=False), loose])
    path = tmp_path / "roto.stl"
    path.write_bytes(trimesh.Trimesh(mesh.vertices, mesh.faces, process=False).export(file_type="stl"))
    return path


def test_repair_closes_holes_and_cleans(make_ctx, tmp_path):
    out = run("reparar-stl", make_ctx("reparar-stl", [_broken(tmp_path)]))
    mesh = _load(Path(out[0]["path"]))
    assert mesh.is_watertight and abs(mesh.volume - 1000) < 1e-6
    note = out[0]["note"]
    assert "1 huecos cerrados" in note and "1 caras degeneradas" in note and "1 repetidas" in note and "piezas sueltas" in note
    assert "cerrada (estanca)" in note


def test_reduce_polygons(make_ctx, tmp_path):
    src = tmp_path / "bola.stl"
    src.write_bytes(trimesh.creation.icosphere(5).export(file_type="stl"))
    out = run("reducir-poligonos", make_ctx("reducir-poligonos", [src], {"reduccion": 80}))
    mesh = _load(Path(out[0]["path"]))
    assert 3500 < len(mesh.faces) < 4600 and "80 % menos" in out[0]["note"].replace("79 %", "80 %").replace("81 %", "80 %")
    out = run("reducir-poligonos", make_ctx("reducir-poligonos", [src], {"triangulos": 1000, "formato_salida": "3mf"}))
    assert out[0]["name"].endswith(".3mf")
    # Con un tope mayor que los triángulos que ya tiene, el modelo se queda como está (antes se reducía por el porcentaje).
    out = run("reducir-poligonos", make_ctx("reducir-poligonos", [src], {"reduccion": 80, "triangulos": 50000}))
    assert len(_load(Path(out[0]["path"])).faces) == 20480
    assert "ya tiene 20.480 triángulos, no más de los 50.000 pedidos" in out[0]["note"]


def test_scale_and_units(make_ctx, tmp_path):
    src = _box(tmp_path)
    out = run("escalar-modelo-3d", make_ctx("escalar-modelo-3d", [src], {"modo": "medida", "eje": "mayor", "medida_mm": 60}))
    assert np.allclose(sorted(_load(Path(out[0]["path"])).extents), [20, 40, 60])
    out = run("escalar-modelo-3d", make_ctx("escalar-modelo-3d", [src], {"factor": 2, "escala_z": 0.5}))
    assert np.allclose(_load(Path(out[0]["path"])).extents, [20, 40, 30])
    # Los factores por eje solo se aplican con «Un factor»: con «Una medida final» no se enseñan (ni el factor).
    from tools.mesh.specs import EscalarOptions

    fields = EscalarOptions.model_json_schema()["properties"]
    assert {k for k, f in fields.items() if f.get("x-show-if") == {"modo": ["factor"]}} == {"factor", "escala_x", "escala_y", "escala_z"}
    assert {k for k, f in fields.items() if f.get("x-show-if") == {"modo": ["medida"]}} == {"eje", "medida_mm"}
    out = run("escalar-modelo-3d", make_ctx("escalar-modelo-3d", [src], {"modo": "medida", "medida_mm": 60, "escala_z": 0.5}))
    assert np.allclose(sorted(_load(Path(out[0]["path"])).extents), [20, 40, 60])
    inches = tmp_path / "pulgadas.stl"
    inches.write_bytes(trimesh.creation.box((1, 2, 3)).export(file_type="stl"))
    out = run("cambiar-unidades-stl", make_ctx("cambiar-unidades-stl", [inches], {"de": "in", "a": "mm"}))
    assert np.allclose(_load(Path(out[0]["path"])).extents, [25.4, 50.8, 76.2]) and "pulgadas → milímetros" in out[0]["note"]
    # Con varios archivos devuelve también el ZIP que el registro declara.
    out = run("cambiar-unidades-stl", make_ctx("cambiar-unidades-stl", [inches, src], {"de": "in", "a": "mm"}))
    assert [Path(o["name"]).suffix for o in out] == [".stl", ".stl", ".zip"]


def test_cut_caps_the_section(make_ctx, tmp_path):
    src = _box(tmp_path)  # 10 × 20 × 30 centrada en el origen
    out = run("cortar-modelo-3d", make_ctx("cortar-modelo-3d", [src], {"eje": "z", "posicion": 25}))
    with zipfile.ZipFile(out[0]["path"]) as zf:
        names = sorted(zf.namelist())
        zf.extractall(tmp_path / "corte")
    assert names == ["caja-debajo.stl", "caja-encima.stl"] and "tapada" in out[0]["note"]
    low = trimesh.load(tmp_path / "corte" / "caja-debajo.stl", force="mesh")
    high = trimesh.load(tmp_path / "corte" / "caja-encima.stl", force="mesh")
    assert low.is_watertight and high.is_watertight
    assert abs(low.volume - 1500) < 1e-3 and abs(high.volume - 4500) < 1e-3
    only = run("cortar-modelo-3d", make_ctx("cortar-modelo-3d", [src], {"unidad_posicion": "mm", "posicion": 0, "conservar": "encima"}))
    assert abs(_load(Path(only[0]["path"])).volume - 3000) < 1e-3
    with pytest.raises(ToolError):
        run("cortar-modelo-3d", make_ctx("cortar-modelo-3d", [src], {"unidad_posicion": "mm", "posicion": 100, "conservar": "encima"}))


def test_separate_and_join(make_ctx, tmp_path):
    a = trimesh.creation.box((10, 10, 10))
    b = trimesh.creation.icosphere(2, 5)
    b.apply_translation((30, 0, 0))
    both = tmp_path / "dos.stl"
    both.write_bytes(trimesh.util.concatenate([a, b]).export(file_type="stl"))
    out = run("separar-piezas", make_ctx("separar-piezas", [both]))
    with zipfile.ZipFile(out[0]["path"]) as zf:
        assert len(zf.namelist()) == 2
    assert "2 piezas separadas" in out[0]["note"]
    one = tmp_path / "uno.stl"
    one.write_bytes(a.export(file_type="stl"))
    two = tmp_path / "otro.stl"
    two.write_bytes(trimesh.creation.box((10, 10, 10)).apply_translation((5, 0, 0)).export(file_type="stl"))
    out = run("unir-modelos", make_ctx("unir-modelos", [one, two], {"fusionar": True, "formato_salida": "stl"}))
    mesh = _load(Path(out[0]["path"]))
    assert abs(mesh.volume - 1500) < 1e-3 and "un solo sólido" in out[0]["note"]  # se solapan 5 mm
    out = run("unir-modelos", make_ctx("unir-modelos", [one, two], {"modo": "distribuir"}))
    from tools.mesh import formats

    model = formats.load(Path(out[0]["path"]), "3mf", 10**6)
    assert [p.name for p in model.parts] == ["uno", "otro"]
    assert model.parts[1].vertices[:, 0].min() >= model.parts[0].vertices[:, 0].max() + 4.99
    with pytest.raises(ToolError):
        run("unir-modelos", make_ctx("unir-modelos", [one]))


def test_analyse_with_filament_estimate(make_ctx, tmp_path):
    import json

    src = _box(tmp_path)
    out = run("analizar-stl", make_ctx("analizar-stl", [src], {"material": "PETG", "relleno": 20, "formato": "json"}))
    data = json.loads(Path(out[0]["path"]).read_text())
    assert data["estanca"] and data["volumen_cm3"] == 6.0 and data["dimensiones_mm"] == {"x": 10.0, "y": 20.0, "z": 30.0}
    est = data["estimacion_filamento"]
    shell = min(6000, 2200 * 1.2)
    expected = (shell + 0.2 * (6000 - shell)) / 1000 * 1.27
    assert est["material"] == "PETG" and abs(est["gramos"] - expected) < 0.1 and "Estimación de PETG" in out[0]["note"]
    text = run("analizar-stl", make_ctx("analizar-stl", [_broken(tmp_path)]))
    body = Path(text[0]["path"]).read_text()
    assert "Estanca (cerrada): no" in body and "no se puede medir" in body


# ——— F7-G (D-254): generadores ———

def _png(tmp_path: Path, name: str, array: np.ndarray) -> Path:
    from PIL import Image

    path = tmp_path / name
    Image.fromarray(array.astype(np.uint8)).save(path)
    return path


def test_svg_extrudes_filled_shapes_with_holes(make_ctx, tmp_path):
    svg = tmp_path / "anillo.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="50mm" viewBox="0 0 100 50">'
                   '<path fill-rule="evenodd" d="M0 0H40V40H0Z M10 10H30V30H10Z"/>'
                   '<rect x="50" y="0" width="20" height="20" fill="none" stroke="black"/>'  # solo trazo: no cuenta
                   '<circle cx="80" cy="20" r="10"/></svg>')
    out = run("svg-a-stl", make_ctx("svg-a-stl", [svg], {"altura_mm": 2}))
    mesh = _load(Path(out[0]["path"]))
    expected = (40 * 40 - 20 * 20 + math.pi * 100) * 2  # cuadrado con agujero y círculo, a 2 mm
    assert mesh.is_watertight and abs(mesh.volume - expected) / expected < 0.01
    assert np.isclose(mesh.extents[2], 2.0)
    out = run("svg-a-stl", make_ctx("svg-a-stl", [svg], {"altura_mm": 2, "ancho_mm": 180, "base_mm": 1}))
    mesh = _load(Path(out[0]["path"]))
    assert mesh.is_watertight and np.isclose(mesh.extents[2], 3.0) and mesh.extents[0] > 180


def test_dxf_closed_outlines_and_linked_lines(make_ctx, tmp_path):
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 5  # centímetros
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (4, 0), (4, 4), (0, 4)], close=True)
    for a, b in (((6, 0), (8, 0)), ((8, 0), (8, 2)), ((8, 2), (6, 2)), ((6, 2), (6, 0))):  # cuadrado de líneas sueltas
        msp.add_line(a, b)
    path = tmp_path / "plano.dxf"
    doc.saveas(path)
    out = run("dxf-a-stl", make_ctx("dxf-a-stl", [path], {"altura_mm": 1}))
    mesh = _load(Path(out[0]["path"]))
    assert abs(mesh.volume - (40 * 40 + 20 * 20) * 1) < 1  # en milímetros


def test_logo_and_image_relief(make_ctx, tmp_path):
    img = np.full((200, 300), 255)
    img[50:150, 40:140] = 0  # cuadrado negro
    img[80:120, 70:110] = 255  # con agujero blanco
    img[60:140, 180:260] = 100  # gris medio
    logo = _png(tmp_path, "logo.png", img)
    out = run("logo-a-stl", make_ctx("logo-a-stl", [logo], {"ancho_mm": 150, "altura_mm": 2, "umbral": 150}))
    mesh = _load(Path(out[0]["path"]))
    assert mesh.is_watertight and np.isclose(mesh.extents[2], 2.0, atol=1e-3)
    px = 150 / 220  # el ancho es el del logo, sin los márgenes de la imagen
    expected = ((100 * 100 - 40 * 40) + 80 * 80) * px * px * 2
    assert abs(mesh.volume - expected) / expected < 0.05
    out = run("imagen-a-stl", make_ctx("imagen-a-stl", [logo], {"niveles": 3, "altura_mm": 3, "base_mm": 1}))
    mesh = _load(Path(out[0]["path"]))
    assert mesh.is_watertight and np.isclose(mesh.extents[2], 4.0, atol=1e-3) and "niveles" in out[0]["note"]


def test_text_to_stl_without_input(make_ctx, tmp_path):
    out = run("texto-a-stl", make_ctx("texto-a-stl", [], {"texto": "Ana\nB-1", "tamano_mm": 10, "altura_mm": 2, "base_mm": 1.5}))
    mesh = _load(Path(out[0]["path"]))
    assert out[0]["name"] == "texto.stl" and mesh.is_watertight and np.isclose(mesh.extents[2], 3.5, atol=1e-3)
    assert 20 < mesh.extents[0] < 60 and "DejaVuSans-Bold" in out[0]["note"]
    with pytest.raises(ToolError):
        run("texto-a-stl", make_ctx("texto-a-stl", [], {"texto": "   "}))


@pytest.mark.parametrize("shape", ["plana", "curva", "cilindrica"])
def test_lithophane_is_watertight(make_ctx, tmp_path, shape):
    gradient = np.tile(np.linspace(0, 255, 120), (80, 1))
    photo = _png(tmp_path, "foto.png", gradient)
    out = run("litofania", make_ctx("litofania", [photo], {"forma": shape, "ancho_mm": 100, "resolucion": 1}))
    mesh = _load(Path(out[0]["path"]))
    assert mesh.is_watertight and mesh.volume > 0
    if shape == "plana":
        assert np.isclose(mesh.extents[2], 3.0, atol=0.05) and np.isclose(mesh.extents[0], 100, atol=0.5)


def test_heightmap_relief(make_ctx, tmp_path):
    ramp = np.tile(np.linspace(0, 255, 64), (32, 1))
    path = _png(tmp_path, "terreno.png", ramp)
    out = run("mapa-de-alturas-a-stl", make_ctx("mapa-de-alturas-a-stl", [path], {"ancho_mm": 64, "altura_mm": 10, "base_mm": 2, "resolucion": 1}))
    mesh = _load(Path(out[0]["path"]))
    assert mesh.is_watertight and np.isclose(mesh.extents[2], 12.0, atol=0.01)
    assert abs(mesh.volume - (2 + 5) * 64 * mesh.extents[1]) / mesh.volume < 0.05  # rampa: altura media 5 sobre la base


# ——— D-256: correcciones de la revisión de F7-B a F7-F ———

def test_child_output_must_be_a_regular_file_inside(make_ctx, tmp_path, monkeypatch):
    """Un hijo comprometido no puede entregar un enlace ni una ruta de fuera de su carpeta de salida."""
    import json as _json
    import os

    from tools.mesh import convert

    secret = tmp_path / "ajeno.txt"
    secret.write_text("SECRETO DE OTRO USUARIO")

    def fake(args, cwd, **kw):
        out = Path(cwd) / "salida"
        mode = fake.mode
        if mode == "symlink":
            os.symlink(secret, out / "modelo.stl")
            target = out / "modelo.stl"
        else:
            target = secret
        (Path(cwd) / "resultado.json").write_text(_json.dumps({"outputs": [{"file": str(target), "name": "modelo.stl", "note": ""}]}))
        import subprocess

        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(convert, "run_engine", fake)
    for fake.mode in ("symlink", "outside"):
        with pytest.raises(ToolError) as err:
            run("stl-a-3mf", make_ctx("stl-a-3mf", [_box(tmp_path)]))
        assert err.value.detail == "engine_output"
    assert secret.read_text() == "SECRETO DE OTRO USUARIO"  # ni movido ni entregado


def test_operations_on_glb_keep_metres_and_y_up(make_ctx, tmp_path):
    glb = Path(run("stl-a-glb", make_ctx("stl-a-glb", [_box(tmp_path)]))[0]["path"])
    out = run("escalar-modelo-3d", make_ctx("escalar-modelo-3d", [glb], {"factor": 1}))
    assert out[0]["name"].endswith(".glb")
    scene = trimesh.load(Path(out[0]["path"]))
    assert np.allclose(scene.extents, (0.01, 0.03, 0.02), atol=1e-4)  # metros y Y vertical, como el GLB de entrada
    cut = run("cortar-modelo-3d", make_ctx("cortar-modelo-3d", [glb], {"eje": "z", "conservar": "debajo", "formato_salida": "stl"}))
    assert np.allclose(sorted(_load(Path(cut[0]["path"])).extents), [10, 15, 20], atol=1e-3)  # cortado a media altura de verdad


def test_vrml_colour_index_roundtrip(tmp_path):
    from tools.mesh import escena, formats

    box = trimesh.creation.box((1, 1, 1))
    colors = np.array([[0, 0, 255, 255] if i % 3 != 1 else [255, 0, 0, 255] for i in range(len(box.faces))], dtype=np.uint8)
    model = formats.Model([formats.Part("caja", box.vertices, box.faces, colors)])
    for ext, writer in (("wrl", escena.write_wrl), ("x3d", escena.write_x3d)):
        path = tmp_path / f"c.{ext}"
        writer(model, path)
        back = escena.read_scene(path, ext, 100)
        assert np.array_equal(back.parts[0].colors, colors), ext


def test_vrml_use_fan_out_is_bounded(tmp_path):
    from tools.mesh import escena

    lines = ["#VRML V2.0 utf8", "DEF L0 Group { children [ Shape { geometry IndexedFaceSet { coord Coordinate { point [ ] } coordIndex [ ] } } ] }"]
    for k in range(1, 14):
        lines.append(f"DEF L{k} Group {{ children [ " + " ".join(f"USE L{k - 1}" for _ in range(4)) + " ] }")
    path = tmp_path / "bomba.wrl"
    path.write_text("\n".join(lines) + "\n")
    import time

    t0 = time.process_time()  # CPU y no reloj: con la máquina ocupada fallaba sin motivo
    with pytest.raises(ToolError):
        escena.read_scene(path, "wrl", 10**6)
    assert time.process_time() - t0 < 30


def test_x3d_with_huge_attributes(tmp_path):
    from tools.mesh import escena, formats

    big = trimesh.creation.icosphere(subdivisions=7)  # atributos de más de 10 MB
    model = formats.Model([formats.Part("bola", big.vertices, big.faces)])
    path = tmp_path / "grande.x3d"
    escena.write_x3d(model, path)
    assert escena.read_scene(path, "x3d", 10**7).triangles == len(big.faces)


def test_amf_constellation_counts_instances_once(tmp_path):
    from tools.mesh import extra

    xml = ('<?xml version="1.0"?><amf unit="millimeter"><object id="1"><mesh><vertices>'
           + "".join(f"<vertex><coordinates><x>{x}</x><y>{y}</y><z>{z}</z></coordinates></vertex>" for x, y, z in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)))
           + "</vertices><volume>" + "<triangle><v1>0</v1><v2>1</v2><v3>2</v3></triangle>" * 6 + "</volume></mesh></object>"
           '<constellation id="2"><instance objectid="1"/></constellation></amf>')
    path = tmp_path / "prusa.amf"
    path.write_text(xml)
    assert extra.read_amf(path, 10).triangles == 6  # antes contaba 12


def test_usd_external_layers_are_rejected(tmp_path):
    pytest.importorskip("pxr")
    from tools.mesh import usd

    outside = tmp_path / "fuera"
    outside.mkdir()
    (outside / "otro.usda").write_text('#usda 1.0\ndef Mesh "M"\n{\n    point3f[] points = [(0,0,0),(1,0,0),(0,1,0)]\n'
                                       '    int[] faceVertexCounts = [3]\n    int[] faceVertexIndices = [0,1,2]\n}\n')
    main = tmp_path / "principal.usda"
    main.write_text(f'#usda 1.0\n(\n    subLayers = [@{outside / "otro.usda"}@]\n)\n')
    with pytest.raises(ToolError) as err:
        usd.read_usd(main, 100)
    assert err.value.detail == "usd_external"


def test_part_names_without_control_characters(make_ctx, tmp_path):
    from tools.mesh import formats

    box = trimesh.creation.box()
    model = formats.Model([formats.Part("nodo\x02raro\x1f", box.vertices, box.faces)])
    formats.clean_names(model)
    assert model.parts[0].name == "nodoraro"


# ——— D-258: correcciones de la revisión de F7-G ———

def test_svg_fill_rule_per_element_and_union(make_ctx, tmp_path):
    """Dos cuadrados que se solapan (el segundo con el giro contrario) se unen; un elemento evenodd no cambia los demás."""
    svg = tmp_path / "solape.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">'
                   '<path d="M0 0H20V20H0Z"/><path d="M10 10V30H30V10Z"/>'
                   '<path fill-rule="evenodd" d="M50 0H70V20H50Z M55 5H65V15H55Z"/></svg>')
    out = run("svg-a-stl", make_ctx("svg-a-stl", [svg], {"altura_mm": 1}))
    mesh = _load(Path(out[0]["path"]))
    assert abs(mesh.volume - (700 + 400 - 100)) < 2  # 20×20 + 20×20 − 10×10 de solape, y el marco con su agujero


def test_svg_corners_are_kept(make_ctx, tmp_path):
    svg = tmp_path / "estrella.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="40mm" viewBox="0 0 40 40">'
                   '<path d="M20 0L25 15L40 15L28 25L32 40L20 30L8 40L12 25L0 15L15 15Z"/></svg>')
    out = run("svg-a-stl", make_ctx("svg-a-stl", [svg], {"altura_mm": 1}))
    mesh = _load(Path(out[0]["path"]))
    assert np.allclose(mesh.bounds[:, :2], [[0, 0], [40, 40]], atol=1e-3)  # las puntas, exactas
    assert len(mesh.vertices) <= 40  # 10 vértices arriba y abajo (más los que añada la triangulación)


def test_dxf_linker_is_fast_with_many_segments(tmp_path):
    import random
    import time

    from tools.mesh.generadores import _link

    n = 6000
    pts = [(math.cos(2 * math.pi * k / n) * 100, math.sin(2 * math.pi * k / n) * 100) for k in range(n)]
    segments = [np.array([pts[k], pts[(k + 1) % n]]) for k in range(n)]
    random.Random(4).shuffle(segments)
    segments = [s[::-1] if k % 2 else s for k, s in enumerate(segments)]
    t0 = time.process_time()  # CPU y no reloj: con la máquina ocupada fallaba sin motivo
    loops = _link(segments)
    assert time.process_time() - t0 < 5
    assert len(loops) == 1 and len(loops[0]) == n


def test_heightmap_16_bit_keeps_its_levels(make_ctx, tmp_path):
    from PIL import Image

    ramp = np.tile(np.linspace(0, 65535, 64), (32, 1)).astype(np.uint16)
    path = tmp_path / "terreno16.png"
    Image.fromarray(ramp).save(path)  # uint16: PNG de 16 bits
    assert Image.open(path).mode.startswith("I")
    out = run("mapa-de-alturas-a-stl", make_ctx("mapa-de-alturas-a-stl", [path], {"ancho_mm": 64, "altura_mm": 10, "base_mm": 2, "resolucion": 1}))
    mesh = _load(Path(out[0]["path"]))
    tops = np.unique(np.round(mesh.vertices[mesh.vertices[:, 2] > 2.01][:, 2], 2))
    assert len(tops) > 30  # una rampa de verdad, no dos alturas
    assert abs(mesh.volume - (2 + 5) * 64 * mesh.extents[1]) / mesh.volume < 0.05


def test_curved_lithophane_reads_correctly_from_outside(make_ctx, tmp_path):
    """Mitad izquierda oscura (gruesa): vista desde fuera (+Y, mirando a −Y), lo grueso queda a la izquierda, en +X."""
    img = np.full((40, 80), 255.0)
    img[:, :40] = 0
    photo = _png(tmp_path, "mitad.png", img)
    out = run("litofania", make_ctx("litofania", [photo], {"forma": "curva", "ancho_mm": 80, "resolucion": 1, "angulo": 90}))
    mesh = _load(Path(out[0]["path"]))
    radius = np.hypot(mesh.vertices[:, 0], mesh.vertices[:, 1])
    thick = mesh.vertices[radius > radius.max() - 0.3]
    assert thick[:, 0].mean() > 5
    with pytest.raises(ToolError) as err:
        run("litofania", make_ctx("litofania", [photo], {"grosor_min": 3, "grosor_max": 1}))
    assert err.value.detail == "litho_thickness"


def test_text_with_missing_glyphs_says_so(make_ctx):
    out = run("texto-a-stl", make_ctx("texto-a-stl", [], {"texto": "Hola 日本"}))
    assert "日" in out[0]["note"]


def test_dxf_blocks_are_exploded(make_ctx, tmp_path):
    """D-261: un bloque insertado dos veces (con escala) cuenta como dos contornos."""
    import ezdxf

    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    block = doc.blocks.new("PIEZA")
    block.add_lwpolyline([(0, 0), (10, 0), (10, 10), (0, 10)], close=True)
    msp = doc.modelspace()
    msp.add_blockref("PIEZA", (0, 0))
    msp.add_blockref("PIEZA", (30, 0), dxfattribs={"xscale": 2, "yscale": 2})
    path = tmp_path / "bloques.dxf"
    doc.saveas(path)
    out = run("dxf-a-stl", make_ctx("dxf-a-stl", [path], {"altura_mm": 1}))
    mesh = _load(Path(out[0]["path"]))
    assert abs(mesh.volume - (100 + 400)) < 1
