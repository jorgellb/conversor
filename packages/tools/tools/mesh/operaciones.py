"""Herramientas de mallas de F7-F (7.20, D-253): reparar-stl, reducir-poligonos, escalar-modelo-3d, cambiar-unidades-stl,
cortar-modelo-3d, separar-piezas, unir-modelos y analizar-stl, con trimesh, manifold3d (Apache-2.0) y fast-simplification
(MIT). Se ejecutan en el proceso hijo de las mallas (D-249), como las conversiones.
"""
from __future__ import annotations

import json
import math

import numpy as np

from core.errors import ErrorCode, ToolError
from tools.mesh import reparacion
from tools.mesh.formats import UNITS_MM, Model, Part, merged
from tools.mesh.poligonos import open_edges

DENSITY = {"PLA": 1.24, "PETG": 1.27, "ABS": 1.04, "TPU": 1.21}  # g/cm³

TEXTS = {
    "es": {
        "repair": "Reparada: {holes} huecos cerrados, {degenerate} caras degeneradas y {duplicates} repetidas quitadas, normales "
                  "orientadas{union}. {state}",
        "union": " y piezas solapadas unidas", "closed": "La malla queda cerrada (estanca).",
        "open": "La malla sigue abierta en {n} aristas: tiene huecos que no se han podido cerrar automáticamente.",
        "is_closed": "La malla está cerrada (estanca).",
        "is_open": "La malla no está cerrada: le faltan caras ({n} aristas sueltas). Pásala por Reparar STL antes de imprimirla.",
        "small": " Se han quitado {n} piezas sueltas pequeñas.", "colors_dropped": "Los colores no se conservan al modificar la malla.",
        "reduced": "{before} → {after} triángulos ({pct} % menos).",
        "reduced_hard": "Con tan pocos triángulos la forma cambia: el volumen varía un {pct} %. Reduce menos si necesitas las medidas exactas.",
        "not_reduced": "El modelo ya tiene {before} triángulos, no más de los {target} pedidos: se deja como está.",
        "scaled": "Escalado × {x:g} en X, × {y:g} en Y y × {z:g} en Z: {dims}.",
        "units": "Unidades: {src} → {dst} (× {f:g}): {dims}.",
        "cut": "Cortado por el plano {axis} = {pos:g} mm{capped}.", "capped": ", con la sección tapada",
        "not_capped": "; sin tapar la sección porque la malla no es cerrada (repárala antes para taparla)",
        "pieces": "{n} piezas separadas.", "one_piece": "El modelo es una sola pieza: no hay nada que separar.",
        "joined": "{n} modelos unidos{union}.", "joined_union": " en un solo sólido (unión booleana)",
        "empty_cut": "El plano no corta el modelo: la parte pedida queda vacía.",
        "estimate": "Estimación de {mat}: {g:.1f} g y {m:.2f} m de filamento de {d} mm con un {r} % de relleno.",
    },
    "en": {
        "repair": "Repaired: {holes} holes closed, {degenerate} degenerate and {duplicates} duplicate faces removed, normals "
                  "oriented{union}. {state}",
        "union": " and overlapping parts merged", "closed": "The mesh is now closed (watertight).",
        "open": "The mesh is still open at {n} edges: it has holes that could not be closed automatically.",
        "is_closed": "The mesh is closed (watertight).",
        "is_open": "The mesh is not closed: some faces are missing ({n} loose edges). Run it through Repair STL before printing it.",
        "small": " {n} small loose parts were removed.", "colors_dropped": "Colours are not kept when the mesh is modified.",
        "reduced": "{before} → {after} triangles ({pct}% fewer).",
        "reduced_hard": "With so few triangles the shape changes: the volume differs by {pct}%. Reduce less if you need exact measurements.",
        "not_reduced": "The model already has {before} triangles, no more than the {target} requested: it is left as it is.",
        "scaled": "Scaled × {x:g} in X, × {y:g} in Y and × {z:g} in Z: {dims}.",
        "units": "Units: {src} → {dst} (× {f:g}): {dims}.",
        "cut": "Cut by the plane {axis} = {pos:g} mm{capped}.", "capped": ", with the section capped",
        "not_capped": "; the section is not capped because the mesh is not closed (repair it first to cap it)",
        "pieces": "{n} separate parts.", "one_piece": "The model is a single part: there is nothing to separate.",
        "joined": "{n} models joined{union}.", "joined_union": " into one solid (boolean union)",
        "empty_cut": "The plane does not cut the model: the requested part is empty.",
        "estimate": "{mat} estimate: {g:.1f} g and {m:.2f} m of {d} mm filament at {r}% infill.",
    },
}


def _t(locale: str) -> dict:
    return TEXTS.get(locale, TEXTS["es"])


def _trimesh(part: Part, process: bool = True):
    import trimesh

    return trimesh.Trimesh(part.vertices, part.faces, process=process)


def _dims(model: Model) -> str:
    v = np.vstack([p.vertices for p in model.parts])
    x, y, z = np.ptp(v, axis=0)
    return f"{x:.2f} × {y:.2f} × {z:.2f} mm"


def edge_stats(mesh) -> tuple[int, int]:
    """(aristas de borde, aristas con más de dos caras)."""
    edges = np.sort(mesh.edges, axis=1)
    _, counts = np.unique(edges, axis=0, return_counts=True)
    return int((counts == 1).sum()), int((counts > 2).sum())


# ——— reparar-stl ———

def repair(model: Model, options: dict, locale: str, notes: list[str]) -> Model:
    """Cada pieza por separado, para que un 3MF con varias siga teniéndolas con su nombre."""
    t = _t(locale)
    count = {"holes": 0, "degenerate": model.dropped, "duplicates": 0, "small": 0, "open": 0, "union": 0}
    parts = [_repair_part(part, options, count) for part in model.parts]
    state = t["closed"] if not count["open"] else t["open"].format(n=count["open"])
    notes.append(t["repair"].format(holes=count["holes"], degenerate=count["degenerate"], duplicates=count["duplicates"],
                                    union=t["union"] if count["union"] else "", state=state)
                 + (t["small"].format(n=count["small"]) if count["small"] else ""))
    if model.has_colors:
        notes.append(t["colors_dropped"])
    return Model([p for p in parts if len(p.faces)], model.unit_mm, set(), model.up)


def _repair_part(part: Part, options: dict, count: dict) -> Part:
    import trimesh

    vertices, faces = part.vertices, part.faces
    size = float(np.linalg.norm(np.ptp(vertices, axis=0)))
    faces, n = reparacion.drop_flat(vertices, faces)
    count["degenerate"] += n
    faces, n = reparacion.drop_repeated(faces)
    count["duplicates"] += n
    if not len(faces):
        return Part(part.name, vertices, faces)
    before = reparacion.holes(faces, len(vertices))
    vertices, faces = reparacion.stitch(vertices, faces, 1e-5 * size)
    if options.get("quitar_sueltas", True):
        bodies = reparacion.Bodies(vertices, faces)
        if 1 < bodies.count <= 10_000:
            # Un resto: menos del 2 % del tamaño de la mayor o, si es un jirón abierto, menos del 10 % y del 1 % de los
            # triángulos. Pocos triángulos no hacen un resto: la peana de una figura o la «I» de un llavero son cajas de 12.
            biggest = bodies.diagonal.max()
            scrap = bodies.diagonal < 0.02 * biggest
            scrap |= ~bodies.closed & (bodies.diagonal < 0.1 * biggest) & (bodies.sizes < 0.01 * len(faces))
            if scrap.any():
                count["small"] += int(scrap.sum())
                faces = faces[~scrap[bodies.labels]]
    forward, _ = reparacion.directed_keys(faces, len(vertices))
    if len(np.unique(forward)) < len(forward) and not reparacion.is_solid(faces, len(vertices)):
        mesh = trimesh.Trimesh(vertices, faces, process=False)
        trimesh.repair.fix_winding(mesh)
        faces = np.asarray(mesh.faces, dtype=np.int64)
    faces = reparacion.fill(vertices, faces)
    bodies = reparacion.Bodies(vertices, faces)
    parent = bodies.parents()
    faces = reparacion.orient(vertices, faces, bodies, parent)
    if options.get("unir_solapes", True) and bodies.count > 1:
        joined = _union(vertices, faces, bodies, parent)
        if joined is not None:
            vertices, faces = joined
            count["union"] += 1
    count["holes"] += max(0, before - reparacion.holes(faces, len(vertices)))
    count["open"] += open_edges(faces, len(vertices))
    used, local = np.unique(faces, return_inverse=True)
    return Part(part.name, vertices[used], local.reshape(-1, 3).astype(np.int64))


def _union(vertices: np.ndarray, faces: np.ndarray, bodies: reparacion.Bodies, parent: np.ndarray):
    """Los cuerpos cerrados que se atraviesan o se tocan, en uno (con sus cavidades); los abiertos se dejan como están.
    `None` si no hay nada que unir."""
    import manifold3d as m3

    volume = np.bincount(bodies.labels, weights=_tetra(vertices, faces), minlength=bodies.count)
    roots = [b for b in range(bodies.count) if bodies.closed[b] and volume[b] > 0]
    if not 2 <= len(roots) <= 5_000:
        return None
    margin = 1e-6 * float(bodies.diagonal.max())
    low, high = bodies.low[roots] - margin, bodies.high[roots] + margin
    if not any(((low[i + 1:] <= high[i]).all(axis=1) & (high[i + 1:] >= low[i]).all(axis=1)).any() for i in range(len(roots))):
        return None
    cavities: dict[int, list[int]] = {}
    for body in range(bodies.count):
        if bodies.closed[body] and volume[body] < 0 and parent[body] >= 0:
            cavities.setdefault(int(parent[body]), []).append(body)
    taken = np.zeros(bodies.count, dtype=bool)
    solids = []
    try:
        for root in roots:
            own = [root, *cavities.get(root, [])]
            solids.append(m3.Manifold(m3.Mesh(vert_properties=np.asarray(vertices, np.float32),
                                              tri_verts=np.asarray(faces[np.isin(bodies.labels, own)], np.uint32))))
            taken[own] = True
        if not all(m.status() == m3.Error.NoError for m in solids):
            return None
        result = m3.Manifold.batch_boolean(solids, m3.OpType.Add)
        apart = sum(m.volume() for m in solids)
        if len(result.decompose()) >= len(solids) and abs(result.volume() - apart) <= 1e-6 * abs(apart):
            return None
        mesh = result.to_mesh()
    except Exception:  # noqa: BLE001 - manifold3d no acepta la malla: se deja sin unir
        return None
    points, triangles = np.asarray(mesh.vert_properties, np.float64)[:, :3], np.asarray(mesh.tri_verts, np.int64)
    rest = faces[~taken[bodies.labels]]
    return np.vstack([points, vertices]), np.vstack([triangles, rest + len(points)])


def _tetra(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Volumen con signo que aporta cada cara; la suma de una pieza cerrada es su volumen."""
    tri = vertices[faces] - vertices.mean(axis=0)
    return np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])) / 6


def _volume(model: Model) -> float | None:
    """El volumen del modelo, si todas sus piezas están cerradas y con las caras orientadas."""
    if not all(reparacion.is_solid(p.faces, len(p.vertices)) for p in model.parts):
        return None
    return float(sum(_tetra(p.vertices, p.faces).sum() for p in model.parts))


# ——— reducir-poligonos ———

def reduce(model: Model, options: dict, locale: str, notes: list[str]) -> Model:
    import fast_simplification

    t = _t(locale)
    before = model.triangles
    target = int(options.get("triangulos", 0) or 0)
    if target and target >= before:
        # Pedir más triángulos de los que tiene no es motivo para reducir por el porcentaje: el modelo ya cumple.
        notes.append(t["not_reduced"].format(before=f"{before:,}".replace(",", "."), target=f"{target:,}".replace(",", ".")))
        return model
    ratio = (1 - target / before) if target else float(options.get("reduccion", 50)) / 100
    ratio = min(0.99, max(0.0, ratio))
    parts = []
    for part in model.parts:
        if len(part.faces) < 8 or ratio <= 0:
            parts.append(Part(part.name, part.vertices, part.faces))
            continue
        points, faces = fast_simplification.simplify(part.vertices.astype(np.float32), part.faces.astype(np.int32), target_reduction=ratio)
        parts.append(Part(part.name, np.asarray(points, np.float64), np.asarray(faces, np.int64)))
    after = sum(len(p.faces) for p in parts)
    notes.append(t["reduced"].format(before=f"{before:,}".replace(",", "."), after=f"{after:,}".replace(",", "."),
                                     pct=round(100 * (1 - after / max(1, before)))))
    reduced = Model(parts, model.unit_mm, set(), model.up)
    old, new = _volume(model), _volume(reduced)
    if old and new is not None and abs(new - old) > 0.02 * abs(old):
        notes.append(t["reduced_hard"].format(pct=round(100 * abs(new - old) / abs(old))))
    if model.has_colors:
        notes.append(t["colors_dropped"])
    return reduced


# ——— escalar-modelo-3d y cambiar-unidades-stl ———

def scale(model: Model, options: dict, locale: str, notes: list[str]) -> Model:
    t = _t(locale)
    v = np.vstack([p.vertices for p in model.parts])
    size = np.ptp(v, axis=0)
    if options.get("modo", "factor") == "medida":
        axis = options.get("eje", "mayor")
        index = int(np.argmax(size)) if axis == "mayor" else "xyz".index(axis)
        if size[index] <= 0:
            raise ToolError(ErrorCode.INVALID_OPTIONS, "mesh_flat")
        f = float(options.get("medida_mm", 100)) / size[index]
        factors = np.array([f, f, f])
    else:
        f = float(options.get("factor", 1.0))
        factors = np.array([f * float(options.get("escala_x", 1.0)), f * float(options.get("escala_y", 1.0)),
                            f * float(options.get("escala_z", 1.0))])
    for part in model.parts:
        part.vertices = part.vertices * factors
        if np.prod(factors) < 0:
            part.faces = part.faces[:, ::-1]
    notes.append(t["scaled"].format(x=factors[0], y=factors[1], z=factors[2], dims=_dims(model)))
    return model


def units(model: Model, options: dict, locale: str, notes: list[str]) -> Model:
    from tools.mesh.pipeline import _unit_label

    t = _t(locale)
    src, dst = options.get("de", "in"), options.get("a", "mm")
    f = UNITS_MM[src] / UNITS_MM[dst]
    for part in model.parts:
        part.vertices = part.vertices * f
    notes.append(t["units"].format(src=_unit_label(src, locale), dst=_unit_label(dst, locale), f=f, dims=_dims(model)))
    return model


# ——— cortar-modelo-3d ———

def cut(model: Model, options: dict, locale: str, notes: list[str]) -> list[tuple[Model, str]]:
    """Cada pieza se corta por su cuenta: una abierta no deja sin tapar a las demás y todas conservan su nombre."""
    t = _t(locale)
    axis = options.get("eje", "z")
    index = "xyz".index(axis)
    lo = min(float(p.vertices[:, index].min()) for p in model.parts)
    hi = max(float(p.vertices[:, index].max()) for p in model.parts)
    pos = float(options.get("posicion", 50))
    position = lo + (hi - lo) * pos / 100 if options.get("unidad_posicion", "porcentaje") == "porcentaje" else pos
    keep = options.get("conservar", "ambas")
    halves: dict[str, list[Part]] = {"debajo": [], "encima": []}
    capped = True
    for part in model.parts:
        below, above, closed = _cut_part(part, index, float(position))
        capped &= closed
        for side, piece in (("debajo", below), ("encima", above)):
            if piece is not None:
                halves[side].append(Part(part.name if len(model.parts) > 1 else side, *piece))
    notes.append(t["cut"].format(axis=axis.upper(), pos=round(float(position), 3), capped=t["capped"] if capped else t["not_capped"]))
    if model.has_colors:
        notes.append(t["colors_dropped"])
    if keep == "ambas" and not (halves["debajo"] and halves["encima"]):
        notes.append(t["empty_cut"])
    names = {"debajo": "debajo" if locale != "en" else "below", "encima": "encima" if locale != "en" else "above"}
    out = [(Model(parts, model.unit_mm, set(), model.up), names[side]) for side, parts in halves.items() if parts and keep in ("ambas", side)]
    if not out:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "mesh_cut_empty")
    return out


def _cut_part(part: Part, index: int, position: float):
    """((vértices, caras) de debajo, las de encima, si la sección queda tapada)."""
    import manifold3d as m3
    import trimesh

    normal = np.zeros(3)
    normal[index] = 1.0
    lo, hi = part.vertices[:, index].min(), part.vertices[:, index].max()
    if hi <= position or lo >= position:  # el plano no la toca: entera a su lado
        whole = (part.vertices, part.faces)
        return (whole, None, True) if hi <= position else (None, whole, True)
    faces = part.faces
    for _attempt in range(2):
        try:
            solid = m3.Manifold(m3.Mesh(vert_properties=np.asarray(part.vertices, np.float32), tri_verts=np.asarray(faces, np.uint32)))
            if solid.status() == m3.Error.NoError:
                above, below = (None if half.is_empty() else half.to_mesh() for half in solid.split_by_plane(tuple(normal), position))
                return (*((np.asarray(m.vert_properties, np.float64)[:, :3], np.asarray(m.tri_verts, np.int64)) if m is not None else None
                          for m in (below, above)), True)
        except Exception:  # noqa: BLE001 - manifold3d no acepta la malla
            pass
        if open_edges(faces, len(part.vertices)):
            break
        # Cerrada, pero con caras del revés: se orientan y se vuelve a intentar.
        mesh = trimesh.Trimesh(part.vertices, faces, process=False)
        trimesh.repair.fix_winding(mesh)
        faces = np.asarray(mesh.faces, dtype=np.int64)
    # `slice_faces_plane` y no `slice_mesh_plane`, que importa shapely aunque no se tape el corte: la imagen no lo lleva.
    halves = []
    for sign in (-1.0, 1.0):
        vertices, cut_faces, _uv = trimesh.intersections.slice_faces_plane(part.vertices, part.faces, normal * sign, np.eye(3)[index] * position)
        halves.append((np.asarray(vertices, np.float64), np.asarray(cut_faces, np.int64)) if len(cut_faces) else None)
    return halves[0], halves[1], False


# ——— separar-piezas ———

def separate(model: Model, options: dict, locale: str, notes: list[str]) -> list[tuple[Model, str]]:
    """Los cuerpos sueltos de cada pieza, con sus colores. Una cavidad va con el cuerpo que la contiene, y dos piezas de un
    3MF que se tocan siguen siendo dos."""
    t = _t(locale)
    minimum = int(options.get("minimo_triangulos", 4) or 1)
    pieces: list[Part] = []
    total = 0
    for part in model.parts:
        bodies = reparacion.Bodies(part.vertices, part.faces)
        total += bodies.count
        if total > 5000:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "mesh_pieces")
        parent = bodies.parents() if bodies.count > 1 else np.full(bodies.count, -1)
        owner = np.arange(bodies.count)
        cavity = (parent >= 0) & (np.sign(bodies.volume) * np.sign(bodies.volume[parent]) < 0) & bodies.closed
        owner[cavity] = parent[cavity]
        body = owner[bodies.labels]
        for n in np.unique(body):
            index = np.flatnonzero(body == n)
            used, local = np.unique(part.faces[index], return_inverse=True)
            pieces.append(Part(part.name, part.vertices[used], local.reshape(-1, 3).astype(np.int64),
                               part.colors[index] if part.colors is not None else None))
    pieces.sort(key=lambda p: -len(p.faces))
    pieces = [p for p in pieces if len(p.faces) >= minimum] or pieces[:1]
    if len(pieces) > 500:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "mesh_pieces")
    notes.append(t["one_piece"] if len(pieces) == 1 else t["pieces"].format(n=len(pieces)))
    if len(model.parts) == 1 and len(pieces) > 1:
        for i, piece in enumerate(pieces, start=1):
            piece.name = f"{piece.name}-{i:03d}"
    return [(Model([p], model.unit_mm, set(), model.up), f"{i:03d}") for i, p in enumerate(pieces, start=1)]


# ——— unir-modelos ———

def join(models: list[tuple[str, Model]], options: dict, locale: str, notes: list[str]) -> Model:
    t = _t(locale)
    parts = []
    gap = float(options.get("separacion_mm", 5))
    cursor = 0.0
    for name, model in models:
        for p in model.parts:
            p.name = name if len(model.parts) == 1 else f"{name}-{p.name}"
        if options.get("modo", "mantener") == "distribuir":
            v = np.vstack([p.vertices for p in model.parts])
            lo, hi = v.min(axis=0), v.max(axis=0)
            shift = np.array([cursor - lo[0], -(lo[1] + hi[1]) / 2, -lo[2]])
            for p in model.parts:
                p.vertices = p.vertices + shift
            cursor += (hi[0] - lo[0]) + gap
        parts += model.parts
    union = ""
    if options.get("fusionar", False):
        import manifold3d as m3

        manifolds = [m3.Manifold(m3.Mesh(vert_properties=np.asarray(p.vertices, np.float32), tri_verts=np.asarray(p.faces, np.uint32)))
                     for p in parts]
        if not all(m.status() == m3.Error.NoError for m in manifolds):
            raise ToolError(ErrorCode.INVALID_OPTIONS, "mesh_not_closed")
        result = m3.Manifold.batch_boolean(manifolds, m3.OpType.Add).to_mesh()
        parts = [Part("union", np.asarray(result.vert_properties, np.float64)[:, :3], np.asarray(result.tri_verts, np.int64))]
        union = t["joined_union"]
        if any(model.has_colors for _name, model in models):
            notes.append(t["colors_dropped"])
    notes.append(t["joined"].format(n=len(models), union=union))
    return Model(parts, 1.0, set(), "z")


# ——— analizar-stl ———

def analyse(model: Model, options: dict, locale: str) -> tuple[str, dict]:
    """Informe (texto o JSON) y su resumen para la nota."""
    t = _t(locale)
    mesh = _trimesh(merged(model).parts[0], process=False)
    boundary, nonmanifold = edge_stats(mesh)
    components = reparacion.components(mesh.vertices, mesh.faces)[1]
    watertight = boundary == 0
    # Dos piezas que se tocan en una arista la comparten entre cuatro caras y siguen encerrando un volumen.
    solid = watertight and reparacion.is_solid(mesh.faces, len(mesh.vertices))
    if watertight and not solid:
        import trimesh

        trimesh.repair.fix_winding(mesh)  # cerrada, con caras del revés: se mide con todas hacia el mismo lado
    volume_mm3 = abs(float(mesh.volume)) if watertight else float("nan")
    area = float(mesh.area)
    size = np.ptp(mesh.vertices, axis=0)
    material = options.get("material", "PLA")
    infill = float(options.get("relleno", 20)) / 100
    wall = float(options.get("paredes_mm", 1.2))
    diameter = float(options.get("diametro", "1.75"))
    estimate = None
    if watertight and volume_mm3 > 0:
        shell = min(volume_mm3, area * wall)
        printed = shell + infill * max(0.0, volume_mm3 - shell)
        grams = printed / 1000 * DENSITY[material]
        metres = printed / (math.pi * (diameter / 2) ** 2) / 1000
        estimate = {"material": material, "gramos": round(grams, 1), "metros": round(metres, 2), "relleno_pct": round(infill * 100),
                    "diametro_mm": diameter, "paredes_mm": wall}
    data = {
        "triangulos": int(len(mesh.faces)), "vertices": int(len(mesh.vertices)), "piezas": components,
        "dimensiones_mm": {"x": round(float(size[0]), 3), "y": round(float(size[1]), 3), "z": round(float(size[2]), 3)},
        "estanca": watertight, "aristas_de_borde": boundary, "aristas_no_manifold": nonmanifold,
        "volumen_cm3": round(volume_mm3 / 1000, 3) if watertight else None, "superficie_cm2": round(area / 100, 3),
        "estimacion_filamento": estimate,
        "aviso": ("La estimación de filamento es aproximada: no tiene en cuenta soportes, balsa ni los ajustes exactos del laminador."
                  if locale != "en" else "The filament estimate is approximate: it ignores supports, rafts and the slicer's exact settings."),
    }
    summary = [f"{data['dimensiones_mm']['x']} × {data['dimensiones_mm']['y']} × {data['dimensiones_mm']['z']} mm",
               t["is_closed"] if watertight else t["is_open"].format(n=boundary)]
    if estimate:
        summary.append(t["estimate"].format(mat=material, g=estimate["gramos"], m=estimate["metros"], d=diameter, r=estimate["relleno_pct"]))
    if options.get("formato", "txt") == "json":
        return json.dumps(data, ensure_ascii=False, indent=2) + "\n", {"summary": " ".join(summary)}
    es = locale != "en"
    lines = [("Análisis del modelo" if es else "Model analysis"), "",
             f"{'Triángulos' if es else 'Triangles'}: {data['triangulos']:,}".replace(",", "." if es else ","),
             f"{'Vértices' if es else 'Vertices'}: {data['vertices']:,}".replace(",", "." if es else ","),
             f"{'Piezas sueltas' if es else 'Loose parts'}: {components}",
             f"{'Dimensiones' if es else 'Dimensions'}: {summary[0]}",
             f"{'Estanca (cerrada)' if es else 'Watertight (closed)'}: {('sí' if es else 'yes') if watertight else 'no'}",
             f"{'Aristas de borde (huecos)' if es else 'Boundary edges (holes)'}: {boundary}",
             f"{'Aristas no manifold' if es else 'Non-manifold edges'}: {nonmanifold}",
             f"{'Volumen' if es else 'Volume'}: {data['volumen_cm3']} cm³" if watertight else
             (f"Volumen: no se puede medir porque la malla no es cerrada" if es else "Volume: cannot be measured because the mesh is not closed"),
             f"{'Superficie' if es else 'Surface'}: {data['superficie_cm2']} cm²", ""]
    if estimate:
        lines += [summary[-1], data["aviso"]]
    return "\n".join(lines) + "\n", {"summary": " ".join(summary)}


OPS = {"reparar-stl": repair, "reducir-poligonos": reduce, "escalar-modelo-3d": scale, "cambiar-unidades-stl": units}
MULTI_OPS = {"cortar-modelo-3d": cut, "separar-piezas": separate}
