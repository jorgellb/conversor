"""gcode-a-bgcode, bgcode-a-gcode, analizar-gcode, gcode-a-imagen, extraer-miniatura-gcode y extraer-gcode-3mf (7.21,
F7-I, D-255). Analizadores propios en Python puro, sin motores externos: el G-code se lee línea a línea."""
from __future__ import annotations

import io
import json
import math
import re
import zipfile
from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip
from tools.base import derived_name, ToolContext, with_batch_zip
from tools.mesh import gcode as G

TEXTS = {
    "es": {"to_bgcode": "G-code binario: {before} → {after} ({pct} % menos), con {thumbs} miniaturas y CRC32.",
           "to_gcode": "G-code de texto de {producer}, con {thumbs} miniaturas y los metadatos en comentarios.",
           "thumbs": "{n} miniaturas extraídas.", "no_thumbs": "El archivo no tiene miniaturas incrustadas.",
           "plates": "{n} placas: G-code y miniaturas.", "layer": "Capa {n} de {total} (Z = {z} mm).", "all": "Todas las capas vistas desde arriba.",
           "time": "Tiempo estimado: {t}.", "filament": "Filamento: {m:.2f} m{g}.", "layers": "{n} capas.",
           "svg_cut": "El SVG lleva los primeros {n} tramos; para verlo todo, usa PNG."},
    "en": {"to_bgcode": "Binary G-code: {before} → {after} ({pct}% smaller), with {thumbs} thumbnails and CRC32.",
           "to_gcode": "Text G-code from {producer}, with {thumbs} thumbnails and the metadata as comments.",
           "thumbs": "{n} thumbnails extracted.", "no_thumbs": "The file has no embedded thumbnails.",
           "plates": "{n} plates: G-code and thumbnails.", "layer": "Layer {n} of {total} (Z = {z} mm).", "all": "All layers seen from above.",
           "time": "Estimated time: {t}.", "filament": "Filament: {m:.2f} m{g}.", "layers": "{n} layers.",
           "svg_cut": "The SVG has the first {n} segments; to see everything, use PNG."},
}


def _t(ctx: ToolContext) -> dict:
    return TEXTS.get(ctx.locale, TEXTS["es"])


def _size(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{max(1, n // 1024)} KB"


def _ext(inp) -> str:
    return (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()


def load_text(inp) -> tuple[bytes, G.Bgcode | None]:
    """El G-code de texto de una entrada .gcode o .bgcode (y el documento binario si lo era)."""
    data = inp.path.read_bytes()
    if data[:4] == G.MAGIC:
        doc = G.read_bgcode(data)
        return G.join_gcode(doc), doc
    if b"\x00" in data[:4096]:
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "gcode_binary")
    return data, None


# ——— Conversiones ———

MAX_TO_BGCODE = 400 * 1024 * 1024


def _run_to_bgcode(ctx: ToolContext) -> list[dict]:
    t = _t(ctx)
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        # El codificador de Heatshrink en Python va a ~1,2 MB/s y la división usa unas 3,5 veces el archivo (D-258).
        if inp.size > MAX_TO_BGCODE:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "gcode_too_big_bgcode")
        text = inp.path.read_bytes()
        doc = G.split_gcode(text)
        if not doc.gcode.strip():
            raise ToolError(ErrorCode.INVALID_OPTIONS, "gcode_empty")
        data = G.write_bgcode(doc, compress=ctx.options.comprimir,
                              progress=lambda f, n=n: ctx.report((n + f) / len(ctx.inputs), None))
        name = derived_name(inp.name, "", "bgcode")
        dst = ctx.output(name)
        dst.write_bytes(data)
        outputs.append({"path": str(dst), "name": name, "note": t["to_bgcode"].format(
            before=_size(len(text)), after=_size(len(data)), pct=min(99, max(0, round(100 * (1 - len(data) / max(1, len(text)))))),
            thumbs=len(doc.thumbnails))})
    return with_batch_zip(ctx, outputs, "gcode-binario.zip")


def _run_to_gcode(ctx: ToolContext) -> list[dict]:
    t = _t(ctx)
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        doc = G.read_bgcode(inp.path.read_bytes())
        name = derived_name(inp.name, "", "gcode")
        dst = ctx.output(name)
        dst.write_bytes(G.join_gcode(doc))
        producer = dict(doc.file_meta).get("Producer") or ("un laminador" if ctx.locale != "en" else "a slicer")
        outputs.append({"path": str(dst), "name": name, "note": t["to_gcode"].format(producer=producer, thumbs=len(doc.thumbnails))})
    return with_batch_zip(ctx, outputs, "gcode.zip")


# ——— Análisis ———

MOVE = re.compile(r"^G0*([0123])(?![\d.])")  # G1, G01 y la forma compacta G1X10Y0E1 (D-258)
WORD = re.compile(r"([XYZEFIJR])\s*(-?\d*\.?\d+)")
# Por orden de preferencia. Bambu y Orca escriben en una línea el tiempo del modelo y el total, que añade la preparación.
TIME_PATTERNS = [
    re.compile(r"^;.*\btotal estimated time:\s*([^;]+)", re.I),  # Bambu Studio y OrcaSlicer
    re.compile(r"^;\s*estimated printing time(?: \(normal mode\))?\s*=\s*(.+)$", re.I),  # PrusaSlicer y OrcaSlicer
    re.compile(r"^;\s*(?:PRINT\.)?TIME:\s*(\d+)\s*$"),  # Cura (segundos)
    re.compile(r"^;\s*(?:Build|Print) time:\s*(.+)$", re.I),  # Simplify3D e ideaMaker
    re.compile(r"^;\s*model printing time:\s*([^;]+)", re.I),
]
CURA_NO_TIME = 6666  # lo que pone CuraEngine cuando no sabe el tiempo (al laminar por órdenes, como OctoPrint)
SLICER = re.compile(r"^;\s*(?:generated by|Generated with|G-Code generated by)\s*(.+?)(?: on .*)?$", re.I)
SLICER_HEADER = re.compile(r"^;\s*((?:BambuStudio|OrcaSlicer|Bambu Studio) v?\d\S*)\s*$")  # sin «generated by»
LENGTH = re.compile(r"^;\s*(?:total )?(?:filament used|filament length) \[mm\]\s*[=:](.+)$", re.I)
WEIGHT = re.compile(r"^;\s*(?:total )?(?:filament used|filament weight) \[g\]\s*[=:](.+)$", re.I)
CURA_LENGTH = re.compile(r"^;\s*Filament used:((?:\s*[\d.]+m\s*,?)+)$", re.I)  # «0.5m, 1.2m», un valor por extrusor
SIMPLIFY_LENGTH = re.compile(r"^;\s*Filament length:\s*([\d.]+) mm", re.I)
SIMPLIFY_WEIGHT = re.compile(r"^;\s*Plastic weight:\s*([\d.]+) g", re.I)
LAYER_COUNT = re.compile(r"^;\s*(?:total layer number:|LAYER_COUNT:|total layers count =)\s*(\d+)\s*$", re.I)
# Una macro de inicio de Klipper: «START_PRINT BED_TEMP=60 EXTRUDER_TEMP=215», sin M104 ni M140.
MACRO = re.compile(r"^[A-Z_][A-Z_\d]*_[A-Z_\d]*\s")
MACRO_NOZZLE = re.compile(r"\b(?:EXTRUDER|HOTEND|NOZZLE|TOOL|PRINT)(?:_?TEMP(?:ERATURE)?)?=(\d+)")
MACRO_BED = re.compile(r"\bBED(?:_?TEMP(?:ERATURE)?)?=(\d+)")
LAYER_MARK = re.compile(r"^;\s*(?:LAYER_CHANGE$|CHANGE_LAYER$|LAYER:-?\d+$|layer \d+, Z = )")
ANY_MARK = re.compile(rb"^; ?(?:LAYER_CHANGE|CHANGE_LAYER|LAYER:-?\d|layer \d+, Z = )", re.M)


def _lines(text: bytes):
    """Las líneas una a una, sin una lista con todas (D-258: `splitlines()` de 1 GB eran varios GB)."""
    for raw in io.BytesIO(text):
        yield raw.decode("utf-8", "replace").strip()


def _command(line: str) -> str:
    """La orden, sin comentario, número de línea («N12») ni suma de comprobación («*71»)."""
    code = line.split(";", 1)[0].strip().upper()
    if code.startswith("N"):
        code = re.sub(r"^N\d+\s*", "", code).split("*", 1)[0].rstrip()
    return code


class _Motion:
    """Posición y extrusión: E absoluto o relativo (M82/M83), XYZ absolutos o relativos (G90/G91), milímetros o pulgadas
    (G21/G20) y G92 (sin ejes, pone E a cero). `step` devuelve los puntos por los que pasa cada G0-G3, con el de partida, y
    lo que extruye; los arcos, en tramos que no se separan más de 0,05 mm de la curva."""

    def __init__(self):
        self.relative_e = False
        self.relative_xyz = False
        self.unit = 1.0
        self.x = self.y = self.z = self.e = 0.0

    def step(self, code: str):
        if m := MOVE.match(code):
            words = {k: float(v) * self.unit for k, v in WORD.findall(code[m.end():])}
            base = (self.x, self.y, self.z) if self.relative_xyz else (0.0, 0.0, 0.0)
            nx = base[0] + words["X"] if "X" in words else self.x
            ny = base[1] + words["Y"] if "Y" in words else self.y
            nz = base[2] + words["Z"] if "Z" in words else self.z
            de = 0.0
            if "E" in words:
                ne = words["E"]
                de = ne if self.relative_e else ne - self.e
                self.e = self.e + ne if self.relative_e else ne
            points = [(self.x, self.y, self.z)]
            if m[1] in "23" and de > 0 and ("R" in words or "I" in words or "J" in words):
                points += _arc(points[0], (nx, ny, nz), words, clockwise=m[1] == "2")
            points.append((nx, ny, nz))
            self.x, self.y, self.z = nx, ny, nz
            return points, de
        if code.startswith("M83"):
            self.relative_e = True
        elif code.startswith("M82"):
            self.relative_e = False
        elif re.match(r"^G0*91(?![\d.])", code):
            self.relative_xyz = True
        elif re.match(r"^G0*90(?![\d.])", code):
            self.relative_xyz = False
        elif re.match(r"^G0*2[01](?![\d.])", code):
            self.unit = 25.4 if re.match(r"^G0*20", code) else 1.0
        elif re.match(r"^G0*92(?![\d.])", code):
            words = dict(WORD.findall(code[3:]))
            if not words:
                self.e = 0.0
            for axis, value in words.items():
                if axis in "XYZE":
                    setattr(self, axis.lower(), float(value) * self.unit)
        return None


def _arc(start: tuple, end: tuple, words: dict[str, float], clockwise: bool) -> list[tuple[float, float, float]]:
    """Los puntos intermedios de un arco G2/G3, con el centro en I/J (desde el punto de partida) o con el radio R."""
    x, y, z = start
    nx, ny, nz = end
    if "R" in words:
        chord, r = math.hypot(nx - x, ny - y), abs(words["R"])
        if not 0 < chord <= 2 * r:
            return []
        h = math.sqrt(max(0.0, r * r - chord * chord / 4)) * (-1 if clockwise == (words["R"] > 0) else 1) / chord
        cx, cy = (x + nx) / 2 - (ny - y) * h, (y + ny) / 2 + (nx - x) * h
    else:
        cx, cy = x + words.get("I", 0.0), y + words.get("J", 0.0)
        r = math.hypot(x - cx, y - cy)
    if not 1e-6 < r < 1e5:
        return []
    a0 = math.atan2(y - cy, x - cx)
    sweep = (math.atan2(ny - cy, nx - cx) - a0) % (2 * math.pi)
    if clockwise:
        sweep -= 2 * math.pi
    if math.hypot(nx - x, ny - y) < 1e-6:
        sweep = -2 * math.pi if clockwise else 2 * math.pi  # la circunferencia entera
    steps = min(360, math.ceil(abs(sweep) / (2 * math.acos(max(0.5, 1 - 0.05 / r)))))
    return [(cx + r * math.cos(a0 + sweep * k / steps), cy + r * math.sin(a0 + sweep * k / steps), z + (nz - z) * k / steps)
            for k in range(1, steps)]


class _Layers:
    """La capa de cada tramo que extruye: la que marca el laminador en sus comentarios o, si no las marca, su altura. Con
    marcas, la línea de purga de antes de la primera no es una capa (con una capa inicial de 0,2 mm y la purga a 0,3, la «capa
    2» era la purga), y un jarrón en espiral, que sube sin parar, tiene las suyas y no una por tramo."""

    def __init__(self, text: bytes):
        self.marked = ANY_MARK.search(text) is not None
        self.index = -1
        self.zs: dict[float, int] = {}  # alturas de la capa en curso
        self.height: list[float | None] = []

    def comment(self, line: str) -> None:
        if self.marked and LAYER_MARK.match(line):
            self._close()
            self.index += 1

    def of(self, z: float) -> float | None:
        """La clave de la capa: su número si hay marcas y su altura si no. `None`, si es la purga."""
        z = round(z, 3)
        if not self.marked:
            return z
        self.zs[z] = self.zs.get(z, 0) + 1
        return self.index if self.index >= 0 else None

    def _close(self) -> None:
        if self.index >= 0:
            self.height.append(max(self.zs, key=lambda z: (self.zs[z], z)) if self.zs else None)
        self.zs = {}

    def heights(self) -> dict[float, float] | None:
        """{clave: altura}, al acabar; `None` si la clave ya es la altura."""
        if not self.marked:
            return None
        self._close()
        self.zs, self.index = {}, -1
        return {n: z for n, z in enumerate(self.height) if z is not None}


def _duration(text: str) -> int | None:
    text = text.strip()
    if text.isdigit():
        return int(text)
    total, found = 0, False
    for value, unit in re.findall(r"(?<!\d)(\d{1,9})\s*([dhms])", text):
        total += int(value) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit]
        found = True
    return total if found else None


def _fmt_duration(seconds: int | None, es: bool) -> str:
    if seconds is None:
        return "desconocido" if es else "unknown"
    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    return f"{h} h {m} min" if h else f"{m} min {s} s"


def _numbers(text: str) -> float | None:
    values = re.findall(r"\d+\.?\d*|\.\d+", text)
    return sum(float(v) for v in values) if values else None


def _comment(line: str, info: dict, state: dict) -> None:
    """Lo que dice el laminador en una línea de comentario, sumando los extrusores."""
    if info["laminador"] is None:
        if m := SLICER.match(line) or SLICER_HEADER.match(line):
            info["laminador"] = m.group(1).strip()[:80]
        elif line.upper().startswith(";FLAVOR:"):
            info["laminador"] = "Cura"  # «;FLAVOR:Marlin» es el firmware, no el laminador
    for rank, pattern in enumerate(TIME_PATTERNS[:state["rank"]]):
        if (m := pattern.match(line)) and (seconds := _duration(m.group(1))) is not None:
            info["tiempo_s"], state["rank"] = seconds, rank
            break
    if line.startswith(";TIME_ELAPSED:"):
        state["elapsed"] = _numbers(line) or 0
    elif (m := LAYER_COUNT.match(line)) and not state["layers"]:
        state["layers"] = int(m.group(1))
    for key, patterns, digits in (("filamento_m_comentario", ((LENGTH, 1000), (CURA_LENGTH, 1), (SIMPLIFY_LENGTH, 1000)), 3),
                                  ("filamento_g_comentario", ((WEIGHT, 1), (SIMPLIFY_WEIGHT, 1)), 2)):
        if not info[key]:
            for pattern, scale in patterns:
                if (m := pattern.match(line)) and (value := _numbers(m.group(1))):
                    info[key] = round(value / scale, digits)
                    break


def analyse(text: bytes) -> dict:
    """Recorrido del G-code: tiempo, filamento y laminador de los comentarios; capas, alturas, caja y longitud de
    extrusión de los movimientos (E absoluto o relativo, M82/M83 y G92), y temperaturas de M104/M109 y M140/M190."""
    motion, layers = _Motion(), _Layers(text)
    extruded = 0.0
    seen: set = set()
    box = [math.inf, math.inf, math.inf, -math.inf, -math.inf, -math.inf]
    temps_nozzle, temps_bed, macro_nozzle, macro_bed = set(), set(), set(), set()
    info: dict = {"laminador": None, "tiempo_s": None, "filamento_m_comentario": None, "filamento_g_comentario": None}
    state = {"rank": len(TIME_PATTERNS), "elapsed": 0, "layers": 0}
    moves = 0
    for line in _lines(text):
        if not line:
            continue
        if line.startswith(";"):
            layers.comment(line)
            _comment(line, info, state)
            continue
        code = _command(line)
        if code.startswith(("M104", "M109")) and (m := re.search(r"[SR](\d+)", code)) and int(m.group(1)) > 0:
            temps_nozzle.add(int(m.group(1)))
        elif code.startswith(("M140", "M190")) and (m := re.search(r"[SR](\d+)", code)) and int(m.group(1)) > 0:
            temps_bed.add(int(m.group(1)))
        elif (step := motion.step(code)) is not None:
            moves += 1
            points, de = step
            if de > 1e-6 and (len(points) > 2 or points[0][:2] != points[-1][:2]):
                extruded += de
                key = layers.of(points[-1][2])
                if key is None:
                    continue
                seen.add(key)
                xs, ys, z = [p[0] for p in points], [p[1] for p in points], points[-1][2]
                box = [min(box[0], *xs), min(box[1], *ys), min(box[2], z), max(box[3], *xs), max(box[4], *ys), max(box[5], z)]
        elif MACRO.match(code):
            macro_nozzle.update(int(v) for v in MACRO_NOZZLE.findall(code) if 100 <= int(v) <= 500)
            macro_bed.update(int(v) for v in MACRO_BED.findall(code) if 0 < int(v) <= 200)
    by_key = layers.heights()
    heights = sorted(seen if by_key is None else {by_key[k] for k in seen if k in by_key})
    if state["elapsed"] and info["tiempo_s"] in (None, CURA_NO_TIME):
        info["tiempo_s"] = int(state["elapsed"])
    return {
        **info,
        "capas": len(heights) if by_key is not None or not heights else state["layers"] or len(heights),
        "altura_maxima_mm": heights[-1] if heights else None,
        "altura_primera_capa_mm": heights[0] if heights else None,
        "caja_mm": None if not heights else {"x": [round(box[0], 2), round(box[3], 2)], "y": [round(box[1], 2), round(box[4], 2)],
                                            "z": [round(box[2], 2), round(box[5], 2)]},
        "extrusion_mm": round(extruded, 1), "temperaturas_boquilla": sorted(temps_nozzle or macro_nozzle),
        "temperaturas_cama": sorted(temps_bed or macro_bed), "movimientos": moves,
    }


def _run_analyse(ctx: ToolContext) -> list[dict]:
    t = _t(ctx)
    es = ctx.locale != "en"
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        text, _doc = load_text(inp)
        data = analyse(text)
        metres = data["filamento_m_comentario"] or data["extrusion_mm"] / 1000
        grams = f" ({data['filamento_g_comentario']:.1f} g)" if data["filamento_g_comentario"] else ""
        summary = [t["time"].format(t=_fmt_duration(data["tiempo_s"], es)), t["filament"].format(m=metres, g=grams), t["layers"].format(n=data["capas"])]
        stem = Path(inp.name).stem.replace(".gcode", "")
        if ctx.options.formato == "json":
            body = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        else:
            box = data["caja_mm"]
            lines = [("Análisis del G-code" if es else "G-code analysis"), "",
                     f"{'Laminador' if es else 'Slicer'}: {data['laminador'] or '—'}",
                     f"{'Tiempo estimado' if es else 'Estimated time'}: {_fmt_duration(data['tiempo_s'], es)}",
                     f"{'Filamento' if es else 'Filament'}: {metres:.2f} m{grams}",
                     f"{'Capas' if es else 'Layers'}: {data['capas']} ({'primera' if es else 'first'} {data['altura_primera_capa_mm']} mm, "
                     f"{'altura' if es else 'height'} {data['altura_maxima_mm']} mm)",
                     f"{'Temperaturas de la boquilla' if es else 'Nozzle temperatures'}: {', '.join(map(str, data['temperaturas_boquilla'])) or '—'} °C",
                     f"{'Temperaturas de la cama' if es else 'Bed temperatures'}: {', '.join(map(str, data['temperaturas_cama'])) or '—'} °C"]
            if box:
                lines.append(f"{'Área impresa' if es else 'Printed area'}: X {box['x'][0]}–{box['x'][1]}, Y {box['y'][0]}–{box['y'][1]} mm")
            lines.append(f"{'Movimientos' if es else 'Moves'}: {data['movimientos']:,}".replace(",", "." if es else ","))
            body = "\n".join(lines) + "\n"
        name = f"{stem}-{'analisis' if es else 'analysis'}.{ctx.options.formato}"
        dst = ctx.output(name)
        dst.write_text(body, encoding="utf-8")
        outputs.append({"path": str(dst), "name": name, "note": " ".join(summary)})
    return with_batch_zip(ctx, outputs, "analisis-gcode.zip")


# ——— Imagen de las trayectorias ———

def _run_image(ctx: ToolContext) -> list[dict]:
    """Trayectorias de extrusión de una capa (o de todas, coloreadas por altura) vistas desde arriba, en PNG o SVG."""
    o = ctx.options
    t = _t(ctx)
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        text, _doc = load_text(inp)
        segments, heights = _segments(text)
        if not segments:
            raise ToolError(ErrorCode.INVALID_OPTIONS, "gcode_no_moves")
        if o.capa > 0:
            if o.capa > len(heights):
                raise ToolError(ErrorCode.INVALID_OPTIONS, "gcode_layer")
            z = heights[o.capa - 1]
            segments = [s for s in segments if s[4] == z]
            note = t["layer"].format(n=o.capa, total=len(heights), z=z)
        else:
            note = t["all"]
        stem = Path(inp.name).stem.replace(".gcode", "")
        name = f"{stem}-{'capa' if ctx.locale != 'en' else 'layer'}-{o.capa}.{o.formato}" if o.capa else f"{stem}.{o.formato}"
        dst = ctx.output(name)
        if o.formato == "svg":
            dst.write_text(_svg(segments, heights), encoding="utf-8")
            if len(segments) > SVG_SEGMENTS:
                note += " " + t["svg_cut"].format(n=f"{SVG_SEGMENTS:,}".replace(",", "." if ctx.locale != "en" else ","))
        else:
            dst.write_bytes(_png(segments, heights, o.tamano))
        outputs.append({"path": str(dst), "name": name, "note": note})
    return with_batch_zip(ctx, outputs, "trayectorias.zip")


def _segments(text: bytes, limit: int = 3_000_000) -> tuple[list[tuple[float, float, float, float, float]], list[float]]:
    motion, layers = _Motion(), _Layers(text)
    out = []
    for line in _lines(text):
        if line.startswith(";"):
            layers.comment(line)
            continue
        step = motion.step(_command(line))
        if step is None:
            continue
        points, de = step
        if de > 1e-6 and (len(points) > 2 or points[0][:2] != points[-1][:2]):
            key = layers.of(points[-1][2])
            if key is None:
                continue
            out += [(a[0], a[1], b[0], b[1], key) for a, b in zip(points, points[1:])]
            if len(out) > limit:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, "gcode_too_many_moves")
    by_key = layers.heights()
    if by_key is not None:
        for n, segment in enumerate(out):  # en el sitio: son hasta tres millones
            out[n] = (*segment[:4], by_key[segment[4]])
    return out, sorted({s[4] for s in out})


def _colour(z: float, heights: list[float]) -> tuple[int, int, int]:
    if len(heights) < 2:
        return (230, 90, 20)
    f = (z - heights[0]) / (heights[-1] - heights[0])
    return (int(40 + 200 * f), int(90 + 60 * (1 - abs(0.5 - f) * 2)), int(220 - 200 * f))


def _png(segments, heights, size: int) -> bytes:
    from PIL import Image, ImageDraw

    xs = [v for s in segments for v in (s[0], s[2])]
    ys = [v for s in segments for v in (s[1], s[3])]
    lo_x, hi_x, lo_y, hi_y = min(xs), max(xs), min(ys), max(ys)
    span = max(hi_x - lo_x, hi_y - lo_y, 1e-6)
    margin = size * 0.04
    scale = (size - 2 * margin) / span
    img = Image.new("RGB", (size, size), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    for x0, y0, x1, y1, z in segments:
        p0 = (margin + (x0 - lo_x) * scale, size - margin - (y0 - lo_y) * scale)
        p1 = (margin + (x1 - lo_x) * scale, size - margin - (y1 - lo_y) * scale)
        draw.line([p0, p1], fill=_colour(z, heights), width=max(1, size // 600))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


SVG_SEGMENTS = 400_000


def _svg(segments, heights) -> str:
    xs = [v for s in segments for v in (s[0], s[2])]
    ys = [v for s in segments for v in (s[1], s[3])]
    lo_x, hi_x, lo_y, hi_y = min(xs), max(xs), min(ys), max(ys)
    w, h = max(hi_x - lo_x, 1e-3), max(hi_y - lo_y, 1e-3)
    by_z: dict[float, list[str]] = {}
    for x0, y0, x1, y1, z in segments[:SVG_SEGMENTS]:
        by_z.setdefault(z, []).append(f"M{x0 - lo_x:.2f} {hi_y - y0:.2f}L{x1 - lo_x:.2f} {hi_y - y1:.2f}")
    paths = "".join(f'<path stroke="rgb{_colour(z, heights)}" d="{"".join(d)}"/>' for z, d in sorted(by_z.items()))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2f}mm" height="{h:.2f}mm" viewBox="0 0 {w:.2f} {h:.2f}">'
            f'<g fill="none" stroke-width="0.4" stroke-linecap="round">{paths}</g></svg>\n')


# ——— Miniaturas ———

def thumbnails_of(inp) -> list[tuple[str, int, int, bytes]]:
    data = inp.path.read_bytes()
    if data[:4] == G.MAGIC:
        return G.read_bgcode(data).thumbnails
    return G.split_gcode(data).thumbnails


def _as_image(fmt: str, data: bytes) -> tuple[str, bytes]:
    if fmt == "qoi":
        return "png", G.qoi_to_png(data)
    return ("jpg" if fmt == "jpg" else "png"), data


def _run_thumbnails(ctx: ToolContext) -> list[dict]:
    t = _t(ctx)
    outputs = []
    for inp in ctx.inputs:
        stem = Path(inp.name).stem.replace(".gcode", "")
        thumbs = thumbnails_of(inp)
        if not thumbs:
            raise ToolError(ErrorCode.INVALID_OPTIONS, "gcode_no_thumbnails")
        for k, (fmt, w, h, data) in enumerate(sorted(thumbs, key=lambda x: -(x[1] * x[2]))):
            ext, image = _as_image(fmt, data)
            name = f"{stem}-{w}x{h}.{ext}"
            dst = ctx.output(name)
            dst.write_bytes(image)
            outputs.append({"path": str(dst), "name": dst.name, "note": t["thumbs"].format(n=len(thumbs)) if k == 0 else None})
    return with_batch_zip(ctx, outputs, "miniaturas.zip")


# ——— .gcode.3mf de Bambu Lab ———

MAX_MEMBER = 1024 * 1024 * 1024


def _copy_limited(src, out, limit: int) -> None:
    """Copia por trozos y para con error al pasar `limit`: nunca un G-code cortado sin avisar (D-258)."""
    total = 0
    while chunk := src.read(1024 * 1024):
        total += len(chunk)
        if total > limit:
            raise ToolError(ErrorCode.LIMIT_EXCEEDED, "gcode3mf_member")
        out.write(chunk)


def _run_gcode_3mf(ctx: ToolContext) -> list[dict]:
    """El G-code de cada placa (Metadata/plate_N.gcode) y sus miniaturas (plate_N.png) de un .gcode.3mf."""
    t = _t(ctx)
    outputs = []
    for inp in ctx.inputs:
        check_zip(inp.path)
        with zipfile.ZipFile(inp.path) as zf:
            names = zf.namelist()
            plates = sorted({m.group(1) for n in names if (m := re.match(r"^Metadata/plate_(\d+)\.gcode$", n))}, key=int)
            if not plates:
                raise ToolError(ErrorCode.INVALID_OPTIONS, "gcode3mf_no_gcode")
            if ctx.options.placa:
                chosen = [p for p in plates if int(p) == ctx.options.placa]
                if not chosen and len(ctx.inputs) == 1:
                    raise ToolError(ErrorCode.INVALID_OPTIONS, "gcode3mf_plate")
                plates = chosen  # con varios archivos, el que no tiene esa placa no se para el lote (D-258)
            stem = re.sub(r"(\.gcode)?\.3mf$", "", Path(inp.name).name, flags=re.I) or "proyecto"
            first = len(outputs)
            for plate in plates:
                for member, ext in ((f"Metadata/plate_{plate}.gcode", "gcode"), (f"Metadata/plate_{plate}.png", "png"),
                                    (f"Metadata/plate_{plate}_small.png", "png")):
                    if member not in names:
                        continue
                    suffix = "-mini" if member.endswith("_small.png") else ""
                    name = f"{stem}-placa-{plate}{suffix}.{ext}" if ctx.locale != "en" else f"{stem}-plate-{plate}{suffix}.{ext}"
                    dst = ctx.output(name)
                    with zf.open(member) as src, open(dst, "wb") as out:
                        _copy_limited(src, out, MAX_MEMBER)
                    outputs.append({"path": str(dst), "name": dst.name})
            if len(outputs) > first:
                outputs[first]["note"] = t["plates"].format(n=len(plates))
    if not outputs:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "gcode3mf_plate")
    return with_batch_zip(ctx, outputs, "placas.zip")


# ——— En el proceso hijo (D-258) ———
# Las seis herramientas descomprimen y recorren datos del usuario (bloques Deflate y Heatshrink, base64, ZIP): se ejecutan
# enteras en el hijo de las mallas, con Landlock y la memoria de datos acotada (MESH_MEMORY_MB). En el trabajador, una
# bomba de unos pocos KB lo mataba sin memoria y la cola lo volvía a intentar.

def _in_child(name: str):
    def run(ctx: ToolContext) -> list[dict]:
        from tools.mesh.convert import run_in_child

        return run_in_child(ctx, f"tools.mesh.gcode_tools:_{name}")

    run.__name__ = name
    return run


run_to_bgcode = _in_child("run_to_bgcode")
run_to_gcode = _in_child("run_to_gcode")
run_analyse = _in_child("run_analyse")
run_image = _in_child("run_image")
run_thumbnails = _in_child("run_thumbnails")
run_gcode_3mf = _in_child("run_gcode_3mf")
