"""Complemento de pytest para pasar las pruebas de herramientas dentro de la imagen de un worker (D-376).

Las pruebas normales corren con todas las librerías juntas y en otra máquina; así no se vio que RAR, 7z y TAR a ZIP mataban el
proceso en su imagen. Con `-p en_imagen` y `GRUPO_WORKER=utils` solo cuentan las pruebas que ejecutan alguna herramienta de ese grupo:
las demás se saltan en cuanto piden una de otro grupo, y las que fallan sin haber ejecutado ninguna (les falta PostgreSQL, un
motor de otra imagen o una librería de pruebas) no son asunto de esta imagen. Lo usa `scripts/test_en_imagen.sh`.
"""
from __future__ import annotations

import builtins
import os
import sys
from collections import Counter
from importlib.machinery import PathFinder
from pathlib import Path

import pytest

GROUP = os.environ.get("GRUPO_WORKER", "")
DEPS = os.environ.get("DEPS_PRUEBAS", "")  # librerías que ha puesto el arnés, detrás de las de la imagen
CODE = "/app/packages/"
HERE = str(Path(__file__).resolve())
current: list[str] = []
seen: set[str] = set()
unloaded: dict[str, str] = {}  # archivos de pruebas que no se han podido cargar en esta imagen, y por qué
ignored: Counter[str] = Counter()  # fallos que no son asunto de esta imagen, por motivo
absent: list[str] = []  # librerías que alguna herramienta puede pedir y la imagen no lleva (tests/librerias.py)


def _keep_test_libraries_from_tools() -> None:
    """Las librerías del arnés son para las pruebas y para ellas mismas: si una herramienta (o una librería de la imagen)
    necesita una que su imagen no lleva, tiene que fallar."""
    if not DEPS:
        return
    real = [p for p in sys.path if p != DEPS]
    names = {p.name.split(".")[0] for p in Path(DEPS).iterdir()}
    borrowed = {n for n in names if n.isidentifier() and PathFinder.find_spec(n, real) is None}
    borrowed -= {"pytest", "_pytest", "pluggy"}  # los pide el complemento de pytest que trae anyio, no una herramienta
    allowed = (DEPS, str(Path(HERE).parents[1]))
    original = builtins.__import__

    def asked_by_test() -> bool:
        """La prueba llama a una función de una librería de la imagen que la importa al vuelo (`to_numpy()` de pypdfium2). Al
        cargarse una librería, en cambio, no se le deja ver las del arnés: creería que la imagen las lleva."""
        frame = sys._getframe(2)
        if frame.f_code.co_name == "<module>":
            return False
        while frame is not None:
            if frame.f_code.co_filename.startswith((*allowed, CODE)):
                return not frame.f_code.co_filename.startswith(CODE)
            frame = frame.f_back
        return False

    def guarded(name, globals=None, locals=None, fromlist=(), level=0):
        source = (globals or {}).get("__file__")
        if level == 0 and source and name.split(".")[0] in borrowed and not str(source).startswith(allowed) and not asked_by_test():
            raise ModuleNotFoundError(f"No module named {name!r} en la imagen de {GROUP}", name=name)
        return original(name, globals, locals, fromlist, level)

    builtins.__import__ = guarded


def _missing_test_library(call) -> bool:
    """A la prueba (no a la herramienta) le falta una librería que esta imagen no lleva."""
    if call.excinfo is None or not call.excinfo.errisinstance(ModuleNotFoundError):
        return False
    frames = [str(entry.path) for entry in call.excinfo.traceback if str(entry.path) != HERE]
    return not frames or not frames[-1].startswith((CODE, "/usr/"))


def pytest_configure(config):
    import tools.base
    from core import registry

    for module in (registry, tools.base):
        if not str(module.__file__).startswith(CODE):
            pytest.exit(f"{module.__name__} no sale de la imagen, sino de {module.__file__}: no se está probando lo que se despliega", returncode=3)
    if GROUP:
        import librerias

        installed = [p for p in sys.path if p != DEPS]
        absent.extend(librerias.missing(GROUP, lambda name: PathFinder.find_spec(name, installed) is not None))
    _keep_test_libraries_from_tools()

    original = registry.load_impl

    def load_impl(spec):
        if spec.route is not None:
            # Según sus opciones va a un worker o a otro (convertir-desde-pdf, a uno por formato): solo se sabe con el trabajo.
            def routed(ctx, *args, **kwargs):
                group = spec.target(ctx.options.model_dump(mode="json"))[0]
                if group != GROUP:
                    pytest.skip(f"{spec.slug_es} con estas opciones es de {group}, no de {GROUP}")
                current.append(spec.slug_es)
                return original(spec)(ctx, *args, **kwargs)

            return routed
        if spec.worker_group != GROUP:
            pytest.skip(f"{spec.slug_es} no es de {GROUP}")
        current.append(spec.slug_es)
        return original(spec)

    registry.load_impl = load_impl


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item):
    current.clear()
    return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.failed and (not current or _missing_test_library(call)):
        ignored[(call.excinfo.exconly() if call.excinfo else "").strip().splitlines()[0][:160]] += 1
        report.outcome, report.longrepr = "skipped", (str(item.path), 0, "no es asunto de esta imagen")
    elif report.when == "call" and report.passed:
        seen.update(current)
    return report


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(collector):
    report = yield
    if report.outcome != "passed":
        why = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        unloaded[collector.path.name] = why.strip().splitlines()[-1].removeprefix("E ").strip()
    if report.failed:  # le falta una librería que esta imagen no lleva
        report.outcome, report.longrepr = "skipped", (str(collector.path), 0, "no se puede cargar en esta imagen")
    return report


def pytest_terminal_summary(terminalreporter):
    from core.registry import load_registry

    mine = {s.slug_es for s in load_registry().specs if s.impl and s.worker_group == GROUP}
    terminalreporter.write_line(f"{GROUP}: probadas {len(seen & mine)} de {len(mine)} herramientas; {ignored.total()} pruebas no iban con esta imagen")
    for line in absent:
        terminalreporter.write_line(f"FALTA {line}")
    for file, why in sorted(unloaded.items()):
        terminalreporter.write_line(f"sin cargar {file}: {why}")
    for why, n in ignored.most_common(8):
        terminalreporter.write_line(f"ajenas ({n}): {why}")
    if mine - seen:
        terminalreporter.write_line("sin probar: " + ", ".join(sorted(mine - seen)))


def pytest_sessionfinish(session, exitstatus):
    if absent or not seen and exitstatus == 0:
        session.exitstatus = 1  # le falta una librería, o ninguna prueba ha llegado a una herramienta: el arnés está roto
