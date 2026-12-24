"""USD y USDZ con usd-core (pxr, LicenseRef-TOST-1.0, 11) (7.18, F7-C, D-250).

- Lectura de .usd, .usda, .usdc y .usdz: cada `UsdGeom.Mesh` con su transformación al mundo, polígonos de cualquier
  número de lados, su color (`displayColor` constante, por cara o por vértice, o el de su material si no lleva textura) y
  las unidades (`metersPerUnit`) y el eje vertical (`upAxis`) de la escena. Las referencias a otros archivos no se
  resuelven fuera del paquete: un USDZ lleva dentro todo lo que usa.
- Escritura de USDZ para la realidad aumentada (Quick Look del iPhone y el iPad): Y vertical, `metersPerUnit` según las
  unidades de destino y un `displayColor` por cara. USD guarda los colores en luz lineal y el resto del código, en sRGB.
Se ejecuta dentro del proceso hijo de las mallas (D-249): pxr es C++ que analiza archivos de usuario.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from core.errors import ErrorCode, ToolError
from tools.mesh.extra import linear_to_srgb, srgb_to_linear
from tools.mesh.formats import DEFAULT_GREY, UNITS_MM, Model, Part
from tools.mesh.poligonos import triangulate

MAX_PRIMS = 100_000


def read_usd(path: Path, max_triangles: int) -> Model:
    from pxr import Ar, Usd, UsdGeom  # noqa: F401 - Ar carga el resolvedor de paquetes

    try:
        stage = Usd.Stage.Open(str(path), Usd.Stage.LoadAll)
    except Exception as exc:  # noqa: BLE001 - pxr lanza Tf.ErrorException
        raise ToolError(ErrorCode.CORRUPT_FILE, "USD ilegible") from exc
    if stage is None:
        raise ToolError(ErrorCode.CORRUPT_FILE, "USD ilegible")
    # Solo capas del propio archivo (o de dentro del USDZ): una subcapa o una referencia a otra ruta del servidor no se lee
    # (D-256; Landlock ya acota lo que se podría abrir).
    root = str(path.resolve())
    for layer in stage.GetUsedLayers():
        real = layer.realPath or ""
        if real and not real.startswith(root) and not layer.anonymous:
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "usd_external")
    meters = UsdGeom.GetStageMetersPerUnit(stage) or 0.01
    up = "z" if UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z else "y"
    model = Model(parts=[], unit_mm=meters * 1000.0, up=up)
    cache = UsdGeom.XformCache()
    total = 0
    for n, prim in enumerate(stage.Traverse(Usd.TraverseInstanceProxies())):
        if n > MAX_PRIMS:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "Escena USD demasiado grande")
        if not prim.IsA(UsdGeom.Mesh):
            continue
        mesh = UsdGeom.Mesh(prim)
        when = Usd.TimeCode.EarliestTime()  # las mallas animadas solo tienen muestras en el tiempo
        points = mesh.GetPointsAttr().Get(when)
        counts = mesh.GetFaceVertexCountsAttr().Get(when)
        indices = mesh.GetFaceVertexIndicesAttr().Get(when)
        if not points or not counts or not indices:
            continue
        verts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        counts = np.asarray(counts, dtype=np.int64)
        indices = np.asarray(indices, dtype=np.int64)
        if counts.sum() != len(indices) or (counts < 3).any():
            raise ToolError(ErrorCode.CORRUPT_FILE, "Malla USD no válida")
        tri_count = int((counts - 2).sum())
        total += tri_count
        if total > max_triangles:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "mesh_triangles")
        starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
        faces, poly = triangulate(verts, indices, counts)
        base = starts[poly]
        if faces.min() < 0 or faces.max() >= len(verts):
            raise ToolError(ErrorCode.CORRUPT_FILE, "Malla USD con índices fuera de rango")
        if mesh.GetOrientationAttr().Get() == UsdGeom.Tokens.leftHanded:
            faces = faces[:, ::-1]
        cache.SetTime(when)
        matrix = np.array(cache.GetLocalToWorldTransform(prim), dtype=np.float64)  # USD: filas (v · M)
        world = (np.c_[verts, np.ones(len(verts))] @ matrix)[:, :3]
        if np.linalg.det(matrix[:3, :3]) < 0:
            faces = faces[:, ::-1]
        colors = None
        primvar = UsdGeom.PrimvarsAPI(prim).GetPrimvar("displayColor")
        if primvar and primvar.HasValue():
            values = np.asarray(primvar.ComputeFlattened(when), dtype=np.float64).reshape(-1, 3)
            interp = primvar.GetInterpolation()
            if len(values):
                if interp == UsdGeom.Tokens.constant:
                    pick = np.zeros(len(faces), dtype=np.int64)
                elif interp == UsdGeom.Tokens.uniform:
                    pick = np.clip(poly, 0, len(values) - 1)
                elif interp == UsdGeom.Tokens.faceVarying:
                    pick = np.clip(base, 0, len(values) - 1)  # el valor del primer vértice de cada polígono
                else:
                    pick = np.clip(faces[:, 0], 0, len(values) - 1)
                rgb = np.round(linear_to_srgb(values[pick]) * 255).astype(np.uint8)
                colors = np.c_[rgb, np.full(len(faces), 255, np.uint8)]
        if colors is None:
            colors = _material_colors(prim, poly, model.lost)
        model.parts.append(Part(prim.GetName() or f"objeto-{len(model.parts) + 1}", world, faces, colors))
    if not model.parts:
        raise ToolError(ErrorCode.CORRUPT_FILE, "El USD no tiene ninguna malla")
    return model


def _material_colors(prim, poly: np.ndarray, lost: set[str]) -> np.ndarray | None:
    """El color difuso de los materiales de la malla y de sus grupos de caras (`GeomSubset`), en sRGB. Una textura no se
    convierte: se apunta en `lost`."""
    from pxr import Usd, UsdGeom, UsdShade

    def diffuse(target):
        material = UsdShade.MaterialBindingAPI(target).ComputeBoundMaterial()[0]
        shader = material.ComputeSurfaceSource()[0] if material else None
        if not shader:
            return None
        color = shader.GetInput("diffuseColor")
        if not color:
            return None
        if color.HasConnectedSource():
            lost.add("textures")
            return None
        value = color.Get()
        opacity = shader.GetInput("opacity")
        alpha = opacity.Get() if opacity and not opacity.HasConnectedSource() else 1.0
        if value is None:
            return None
        rgba = np.append(linear_to_srgb(np.array(value, dtype=np.float64)), 1.0 if alpha is None else float(alpha))
        return np.round(np.clip(rgba, 0, 1) * 255).astype(np.uint8)

    whole = diffuse(prim)
    colors = np.tile(whole if whole is not None else np.array(DEFAULT_GREY, dtype=np.uint8), (len(poly), 1))
    painted = whole is not None
    for subset in UsdShade.MaterialBindingAPI(prim).GetMaterialBindSubsets():
        color = diffuse(subset.GetPrim())
        if color is not None and subset.GetElementTypeAttr().Get() == UsdGeom.Tokens.face:
            chosen = np.asarray(subset.GetIndicesAttr().Get(Usd.TimeCode.EarliestTime()) or [], dtype=np.int64)
            colors[np.isin(poly, chosen)] = color
            painted = True
    return colors if painted else None


def _material(stage, path: str, color):
    from pxr import Gf, Sdf, UsdShade

    material = UsdShade.Material.Define(stage, Sdf.Path(path))
    shader = UsdShade.Shader.Define(stage, Sdf.Path(path + "/Superficie"))
    shader.CreateIdAttr("UsdPreviewSurface")
    shader.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*srgb_to_linear(np.array(color[:3]) / 255.0).tolist()))
    shader.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(0.6)
    shader.CreateInput("metallic", Sdf.ValueTypeNames.Float).Set(0.0)
    if len(color) > 3 and color[3] < 255:
        shader.CreateInput("opacity", Sdf.ValueTypeNames.Float).Set(color[3] / 255.0)
    material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    return material


def write_usdz(model: Model, dst: Path, unit: str) -> None:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdShade, UsdUtils, Vt

    usdc = dst.with_suffix(".usdc")
    stage = Usd.Stage.CreateNew(str(usdc))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.y)
    UsdGeom.SetStageMetersPerUnit(stage, UNITS_MM[unit] / 1000.0)
    root = UsdGeom.Xform.Define(stage, "/Modelo")
    stage.SetDefaultPrim(root.GetPrim())
    used: set[str] = set()
    for n, part in enumerate(model.parts, start=1):
        name = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in part.name)[:60] or "pieza"
        if not name[0].isalpha():
            name = f"p_{name}"
        while name in used:
            name = f"{name}_{n}"
        used.add(name)
        mesh = UsdGeom.Mesh.Define(stage, Sdf.Path(f"/Modelo/{name}"))
        mesh.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(part.vertices, dtype=np.float32)))
        mesh.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(part.faces), 3, dtype=np.int32)))
        mesh.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.ascontiguousarray(part.faces.reshape(-1), dtype=np.int32)))
        mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        mesh.CreateDoubleSidedAttr(False)
        lo, hi = part.vertices.min(axis=0), part.vertices.max(axis=0)
        mesh.CreateExtentAttr(Vt.Vec3fArray([Gf.Vec3f(*lo.tolist()), Gf.Vec3f(*hi.tolist())]))
        if part.colors is not None:
            primvar = UsdGeom.PrimvarsAPI(mesh).CreatePrimvar("displayColor", Sdf.ValueTypeNames.Color3fArray, UsdGeom.Tokens.uniform)
            primvar.Set(Vt.Vec3fArray.FromNumpy(np.ascontiguousarray(srgb_to_linear(part.colors[:, :3] / 255.0), dtype=np.float32)))
            # Quick Look no pinta displayColor: un material UsdPreviewSurface por color, atado a un GeomSubset (D-256).
            from tools.mesh.formats import color_groups

            for k, (color, idx) in enumerate(color_groups(part.colors, len(part.faces), max_colors=64)):
                material = _material(stage, f"/Modelo/Materiales/{name}_{k}", color)
                subset = UsdGeom.Subset.Define(stage, Sdf.Path(f"/Modelo/{name}/color_{k}"))
                subset.CreateElementTypeAttr(UsdGeom.Tokens.face)
                subset.CreateFamilyNameAttr("materialBind")
                subset.CreateIndicesAttr(Vt.IntArray.FromNumpy(np.ascontiguousarray(idx, dtype=np.int32)))
                UsdShade.MaterialBindingAPI.Apply(subset.GetPrim()).Bind(material)
    stage.GetRootLayer().Save()
    if not UsdUtils.CreateNewUsdzPackage(Sdf.AssetPath(str(usdc)), str(dst)):
        raise ToolError(ErrorCode.ENGINE_FAILED, "No se pudo crear el USDZ")
    usdc.unlink(missing_ok=True)
