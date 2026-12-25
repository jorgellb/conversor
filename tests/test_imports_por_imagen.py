"""Cada herramienta se puede cargar con las librerías de su imagen (D-285). Aquí están todas instaladas juntas, así que se
recorre lo que importan sus módulos al cargarse. La CI de imágenes lo comprueba además en cada una (check_images.sh)."""
from __future__ import annotations

import ast
import re
import sys
import tomllib
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, packages_distributions, requires
from pathlib import Path

import librerias
import pytest
from packaging.requirements import Requirement

from core.registry import load_registry

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {"tools": ROOT / "packages/tools", "core": ROOT / "packages/core"}
# Nombre del paquete instalable de lo que no se llama igual que su módulo.
DISTRIBUTION = {"PIL": "pillow", "OCP": "cadquery-ocp-novtk", "docx": "python-docx", "pptx": "python-pptx", "yaml": "pyyaml",
                "pptx2md": "python-pptx", "fontTools": "fonttools", "pyhanko_certvalidator": "pyhanko-certvalidator", "svgelements": "svgelements",
                "facturx": "factur-x", "psd_tools": "psd-tools", "libarchive": "libarchive-c"}

# Lo que siempre instala otro paquete del mismo grupo.
BROUGHT_BY = {"lxml": {"python-docx", "python-pptx"}, "numpy": {"faster-whisper", "onnxruntime"}, "asn1crypto": {"pyhanko"}}


def _name(requirement: str) -> str:
    return re.split(r"[\[=<>!~; ]", requirement)[0].lower().replace("_", "-")


@lru_cache
def _extras() -> dict[str, set[str]]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    common = {_name(r) for r in project["dependencies"]}
    return {k: common | {_name(r) for r in v} for k, v in project["optional-dependencies"].items()}


def _brought(group: str) -> set[str]:
    """Todo lo que instala ese grupo, también de rebote, según lo que declara cada paquete."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pending = [Requirement(r) for r in project["dependencies"] + project["optional-dependencies"][group]]
    seen: set[tuple[str, frozenset[str]]] = set()
    while pending:
        wanted = pending.pop()
        key = (_name(wanted.name), frozenset(wanted.extras))
        if key in seen:
            continue
        seen.add(key)
        try:
            needs = [Requirement(r) for r in requires(wanted.name) or ()]
        except PackageNotFoundError:
            continue
        pending += [n for n in needs if n.marker is None or any(n.marker.evaluate({"extra": e}) for e in ("", *wanted.extras))]
    return {name for name, _ in seen}


def _file(module: str) -> Path | None:
    base = PACKAGES[module.split(".")[0]] / Path(*module.split("."))
    return next((p for p in (base.with_suffix(".py"), base / "__init__.py") if p.is_file()), None)


def _top_level(tree: ast.Module):
    """Imports que se ejecutan al cargar el módulo: fuera de funciones y de `if TYPE_CHECKING`."""
    pending = list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        elif isinstance(node, ast.If) and "TYPE_CHECKING" not in ast.dump(node.test):
            pending += node.body + node.orelse
        elif isinstance(node, ast.ClassDef):
            pending += node.body


@lru_cache(maxsize=None)
def _imports(module: str) -> frozenset[str]:
    path = _file(module)
    if path is None:
        return frozenset()
    found: set[str] = set()
    for node in _top_level(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif node.module and not node.level:
            found.add(node.module)
            if node.module.split(".")[0] in PACKAGES:  # `from tools.pdf import raster` carga también el submódulo
                found |= {f"{node.module}.{a.name}" for a in node.names if _file(f"{node.module}.{a.name}")}
    return frozenset(found)


def _third_party(module: str) -> dict[str, str]:
    """{librería: módulo nuestro que la carga} de todo lo que arrastra `module`."""
    seen, queue, libs = {module}, [module], {}
    while queue:
        current = queue.pop()
        for name in _imports(current):
            top = name.split(".")[0]
            if top in PACKAGES:
                if name not in seen:
                    seen.add(name)
                    queue.append(name)
            elif top not in sys.stdlib_module_names:
                libs.setdefault(top, current)
    return libs


SPECS = [s for s in load_registry().specs if s.impl and s.worker_group]


def test_heavy_import_is_seen():
    assert "pikepdf" in _third_party("tools.pdf.common") and "pikepdf" not in _third_party("tools.mesh.convert")


@pytest.mark.parametrize("group", sorted({s.worker_group for s in SPECS}))
def test_each_tool_loads_with_the_libraries_of_its_image(group):
    installed = _extras()[group]
    missing = set()
    for spec in (s for s in SPECS if s.worker_group == group):
        for lib, where in _third_party(spec.impl.partition(":")[0]).items():
            # Solo cuenta lo que el proyecto declara: lo que llega de rebote (lxml de python-docx…) no se puede saber aquí.
            dist = DISTRIBUTION.get(lib, lib.lower().replace("_", "-"))
            if dist not in installed and not BROUGHT_BY.get(dist, set()) & installed and any(dist in extra for extra in _extras().values()):
                missing.add(f"{spec.slug_es}: {lib} ({where})")
    assert not missing


@pytest.mark.parametrize("group", sorted({s.worker_group for s in SPECS}))
def test_each_image_has_what_its_code_may_ask_for_later(group):
    """Lo mismo que se comprueba dentro de cada imagen (D-420), también lo que se importa dentro de una función: antes solo salía allí."""
    if group == "convert":  # lo que trae Docling de rebote solo se sabe donde está instalado: en la CI, en su propio job
        pytest.importorskip("docling")
    installed, known = _brought(group), packages_distributions()

    def has(library: str) -> bool:
        return library not in known or any(_name(d) in installed for d in known[library])

    assert not librerias.missing(group, has)
