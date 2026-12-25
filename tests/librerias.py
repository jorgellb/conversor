"""¿Qué librerías puede llegar a pedir el código de cada herramienta, y las lleva la imagen de su worker? (D-420)

Las pruebas dentro de la imagen solo ven lo que ejecutan: un correo con un CSV adjunto fallaba en producción porque a `media` le faltaba
una librería, y ninguna prueba lo decía. Aquí se siguen los `import` del código, también los de dentro de las funciones, desde cada
herramienta. Lo usa `tests/en_imagen.py` dentro de cada imagen, donde se sabe de verdad qué hay instalado.
"""
from __future__ import annotations

import ast
import sys
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

# Trabajos que cambian de worker a mitad (ctx.handoff) o según sus opciones (`route`): su código también se carga allí.
ALSO = {
    "ocr": ("tools.ai.", "tools.av.voz", "tools.office.accesible", "tools.utils.facturas.", "tools.pdf.texto", "tools.convert.hub"),
    "ai": ("tools.ai.", "tools.utils.facturas.desde_pdf"),
    "av": ("tools.ai.subtitulos",),
    "sign": ("tools.sign.",),
    "office": ("tools.convert.pdf_a_word", "tools.convert.hub"),  # el modo fiel
    "pdf": ("tools.convert.hub",),
}
_OCR = "el OCR y el PDF/A se hacen en `ocr`, adonde pasa el trabajo"
_MARKDOWN = "solo lo usan markdown-a-pdf y compañía, en `office`"
_CIFRADO = "abrir un DOCX, XLSX o PPTX con contraseña para pasarlo a PDF (D-482): `office`"
_MALLAS = "las usan otras herramientas de mallas, en `mesh`"
# Lo que se ve en el código pero no se ejecuta en esa imagen, con el motivo.
ELSEWHERE = {
    "ai": {"faster_whisper": "la transcripción se hace en `av`", "ocrmypdf": _OCR},
    "av": {"charset_normalizer": "textos y CSV sueltos: `office`", "img2pdf": "webs e imágenes a PDF: `office`", "openpyxl": "CSV y hojas: `office`",
           "markdown_it": _MARKDOWN, "mdit_py_plugins": _MARKDOWN, "pygments": _MARKDOWN, "ocrmypdf": _OCR,
           "olefile": _CIFRADO},
    "cad": {"fast_simplification": _MALLAS, "manifold3d": _MALLAS, "pxr": _MALLAS, "pyassimp": _MALLAS, "svgelements": _MALLAS, "vtracer": _MALLAS},
    "convert": {"img2pdf": _OCR, "ocrmypdf": _OCR},
    "media": {"docx": _OCR, "ocrmypdf": _OCR, "signxml": "comprobar facturas: `utils`", "markdown_it": _MARKDOWN, "mdit_py_plugins": _MARKDOWN,
              "pygments": _MARKDOWN},
    "mesh": {"OCP": "STEP, IGES y BREP: `cad`"},
    "ocr": {"openpyxl": "la hoja de ticket-a-excel la escribe `ai`"},
    "office": {"docx": _OCR, "ocrmypdf": _OCR},
    "pdf": {"ocrmypdf": _OCR, "pkcs11": "el sello se pone en `sign`"},
    "sign": {"docx": _OCR, "img2pdf": _OCR, "ocrmypdf": _OCR, "numpy": "muestras de los TIFF: `verificar-firma` no abre imágenes"},
    "utils": {"docx": _OCR, "img2pdf": _OCR, "ocrmypdf": _OCR, "markdown_it": _MARKDOWN, "mdit_py_plugins": _MARKDOWN, "pygments": _MARKDOWN,
              "olefile": _CIFRADO},
}


def _file(module: str) -> Path | None:
    import core
    import tools

    top, *rest = module.split(".")
    base = Path({"core": core, "tools": tools}[top].__path__[0]).joinpath(*rest)
    if rest and base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    return base / "__init__.py" if (base / "__init__.py").is_file() else None


@lru_cache(maxsize=None)
def _imports(file: Path) -> tuple[tuple[str, str | None, str], ...]:
    """(módulo, nombre importado, función que lo pide o «» si es al cargar). Lo que va con `except ImportError` no es obligatorio."""
    found: list[tuple[str, str | None, str]] = []

    def optional(node: ast.Try) -> bool:
        return any(h.type is None or any(n in ast.dump(h.type) for n in ("ImportError", "ModuleNotFoundError")) for h in node.handlers)

    def visit(node: ast.AST, where: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Import):
                found.extend((alias.name, None, where) for alias in child.names)
            elif isinstance(child, ast.ImportFrom) and child.level == 0:
                found.extend((child.module, alias.name, where) for alias in child.names)
            elif not (isinstance(child, ast.Try) and optional(child) or isinstance(child, ast.If) and "TYPE_CHECKING" in ast.dump(child.test)):
                visit(child, where or child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else where)

    visit(ast.parse(file.read_text("utf-8")), "")
    return tuple(found)


def reachable(module: str, loading_only: bool = False) -> dict[str, str]:
    """Librerías de fuera a las que se llega desde `module`, cada una con el camino. `loading_only`: solo lo que hace falta para cargarlo."""
    seen: set[str] = set()
    out: dict[str, str] = {}
    pending = [(module, module)]
    while pending:
        current, trail = pending.pop()
        file = _file(current)
        if file is None or current in seen:
            continue
        seen.add(current)
        for name, member, where in _imports(file):
            if loading_only and where:
                continue
            top = name.split(".")[0]
            if top in ("core", "tools"):
                own = f"{name}.{member}" if member and _file(f"{name}.{member}") else name
                pending.append((own, f"{trail} > {own}"))
            elif top not in sys.stdlib_module_names:
                out.setdefault(top, f"{trail} [{where or 'al cargar'}]")
    return out


def missing(group: str, has: Callable[[str], bool]) -> list[str]:
    """Las librerías que alguna herramienta del grupo puede pedir y no están, según `has`."""
    from core.registry import load_registry

    specs = [s for s in load_registry().specs if s.impl]
    lines: dict[str, str] = {}
    for spec in specs:
        module = spec.impl.split(":")[0]
        if spec.worker_group == group:
            wanted, excused = reachable(module), ELSEWHERE.get(group, {})
        elif module.startswith(ALSO.get(group, ())):
            wanted, excused = reachable(module, loading_only=True), {}
        else:
            continue
        for library, trail in wanted.items():
            if library not in excused and not has(library):
                lines.setdefault(library, f"{library}: la pide {spec.slug_es}, {trail}")
    return sorted(lines.values())
