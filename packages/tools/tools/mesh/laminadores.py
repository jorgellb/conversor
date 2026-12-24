"""Lo que un proyecto 3MF de Bambu Studio, OrcaSlicer o PrusaSlicer guarda fuera de la norma: qué volumen es pieza y cuál
es un modificador, un bloqueador de soportes o un hueco, cómo se llama cada uno y con qué filamento (y color) se imprime.

Sin leerlo, los modificadores salían como geometría: un llavero con un cubo modificador de 60 mm daba un cubo de 60 mm.

- Bambu y Orca: `Metadata/model_settings.config` (un `<part id subtype>` por componente del objeto) y los colores de los
  filamentos en `Metadata/project_settings.config` (JSON, `filament_colour`).
- PrusaSlicer: una sola malla por objeto y `Metadata/Slic3r_PE_model.config` dice qué triángulos son de cada volumen
  (`<volume firstid lastid>`); los colores, en `Metadata/Slic3r_PE.config` (`extruder_colour` y `filament_colour`).
"""
from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, recover=False)
MAX_CONFIG = 64 * 1024 * 1024
PART, NEGATIVE, OTHER = "pieza", "hueco", "otro"
KINDS = {"normal_part": PART, "negative_part": NEGATIVE, "modifier_part": OTHER, "support_enforcer": OTHER, "support_blocker": OTHER,
         "ModelPart": PART, "NegativeVolume": NEGATIVE, "ParameterModifier": OTHER, "SupportEnforcer": OTHER, "SupportBlocker": OTHER}
MODEL_FILE = re.compile(r"\.(stl|stp|step|obj|3mf|amf|off)$", re.IGNORECASE)
PAINTED = re.compile(rb'(?:paint_color|mmu_segmentation)="')


@dataclass
class Volume:
    name: str = ""
    kind: str = PART
    extruder: int = 0  # 0: el del objeto
    first: int = -1  # triángulos del objeto que ocupa (PrusaSlicer)
    last: int = -1


@dataclass
class Item:
    name: str = ""
    extruder: int = 0
    by_id: dict[int, Volume] = field(default_factory=dict)  # Bambu y Orca: por el número del componente
    ranges: list[Volume] = field(default_factory=list)  # PrusaSlicer


@dataclass
class Project:
    objects: dict[int, Item] = field(default_factory=dict)
    colors: list[tuple[int, int, int, int]] = field(default_factory=list)
    painted: bool = False  # con colores pintados sobre la malla

    def color(self, item: Item, volume: Volume | None) -> tuple[int, int, int, int] | None:
        extruder = (volume.extruder if volume is not None else 0) or item.extruder or 1
        return self.colors[extruder - 1] if 0 < extruder <= len(self.colors) else None


def _read(zf: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    return zf.read(info) if info.file_size <= MAX_CONFIG else None


def _int(value: str | None) -> int:
    try:
        return int(value or 0)
    except ValueError:
        return 0


def _metadata(element) -> dict[str, str]:
    return {m.get("key", ""): m.get("value", "") for m in element.iterfind("metadata")}


def _name(text: str) -> str:
    return MODEL_FILE.sub("", text.strip())


def _hex(text: str) -> tuple[int, int, int, int] | None:
    m = re.fullmatch(r"#([0-9A-Fa-f]{6})([0-9A-Fa-f]{2})?", text.strip().strip('"'))
    return (*bytes.fromhex(m[1]), int(m[2], 16) if m[2] else 255) if m else None  # type: ignore[return-value]


def _objects(raw: bytes) -> dict[int, Item]:
    root = etree.fromstring(raw, PARSER)
    if root.getroottree().docinfo.internalDTD is not None:
        return {}
    out = {}
    for element in root.iterfind("object"):
        data = _metadata(element)
        item = Item(_name(data.get("name", "")), _int(data.get("extruder")))
        for part in element.iterfind("part"):
            data = _metadata(part)
            item.by_id[_int(part.get("id"))] = Volume(_name(data.get("name", "")), KINDS.get(part.get("subtype", ""), PART), _int(data.get("extruder")))
        for part in element.iterfind("volume"):
            data = _metadata(part)
            kind = KINDS.get(data.get("volume_type", ""), OTHER if data.get("modifier") == "1" else PART)
            item.ranges.append(Volume(_name(data.get("name", "")), kind, _int(data.get("extruder")), _int(part.get("firstid")), _int(part.get("lastid"))))
        out[_int(element.get("id"))] = item
    return out


def _bambu_colors(raw: bytes) -> list:
    values = json.loads(raw).get("filament_colour")
    return [_hex(v) if isinstance(v, str) else None for v in values] if isinstance(values, list) else []


def _prusa_colors(raw: bytes) -> list:
    # Solo espacios de la misma línea: con «\s», un archivo de líneas vacías se recorría entero desde cada una.
    found = dict(re.findall(r"(?m)^;?[ \t]*(extruder_colour|filament_colour)[ \t]*=(.*)$", raw.decode("utf-8", "replace")))
    lists = [[_hex(v) for v in found.get(key, "").split(";")] for key in ("extruder_colour", "filament_colour")]
    return [next((c[k] for c in lists if k < len(c) and c[k]), None) for k in range(max(len(c) for c in lists))]


def read_project(path: Path) -> Project:
    """Vacío si el 3MF no es de un laminador o si su configuración no se entiende."""
    project = Project()
    try:
        with zipfile.ZipFile(path) as zf:
            for name, colors, read_colors in (("Metadata/model_settings.config", "Metadata/project_settings.config", _bambu_colors),
                                              ("Metadata/Slic3r_PE_model.config", "Metadata/Slic3r_PE.config", _prusa_colors)):
                raw = _read(zf, name)
                if raw is None:
                    continue
                project.objects = _objects(raw)
                settings = _read(zf, colors)
                if settings is not None:
                    values = read_colors(settings)
                    project.colors = [c or (200, 200, 200, 255) for c in values] if any(values) else []
                break
            if project.objects:
                for info in zf.infolist():
                    if info.filename.lower().endswith(".model") and not project.painted:
                        project.painted = _contains(zf, info)
    except (etree.XMLSyntaxError, ValueError, KeyError, AttributeError, zipfile.BadZipFile):
        return Project()
    return project


def _contains(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bool:
    tail = b""
    with zf.open(info) as f:
        while block := f.read(1 << 20):
            if PAINTED.search(tail + block):
                return True
            tail = block[-32:]
    return False
