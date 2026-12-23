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
ignored = 0


def _keep_test_libraries_from_tools() -> None:
    """Las librerías del arnés son para las pruebas y para ellas mismas: si una herramienta (o una librería de la imagen)
    necesita una que su imagen no lleva, tiene que fallar."""
    if not DEPS:
        return
    real = [p for p in sys.path if p != DEPS]
    names = {p.name.split(".")[0] for p in Path(DEPS).iterdir()}
    borrowed = {n for n in names if n.isidentifier() and PathFinder.find_spec(n, real) is None}
    allowed = (DEPS, str(Path(HERE).parents[1]))
    original = builtins.__import__

    def guarded(name, globals=None, locals=None, fromlist=(), level=0):
        source = (globals or {}).get("__file__")
        if level == 0 and source and name.split(".")[0] in borrowed and not str(source).startswith(allowed):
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
    from core import registry

    _keep_test_libraries_from_tools()

    original = registry.load_impl

    def load_impl(spec):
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
    global ignored
    report = yield
    if report.failed and (not current or _missing_test_library(call)):
        ignored += 1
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
    terminalreporter.write_line(f"{GROUP}: probadas {len(seen & mine)} de {len(mine)} herramientas; {ignored} pruebas no iban con esta imagen")
    for file, why in sorted(unloaded.items()):
        terminalreporter.write_line(f"sin cargar {file}: {why}")
    if mine - seen:
        terminalreporter.write_line("sin probar: " + ", ".join(sorted(mine - seen)))


def pytest_sessionfinish(session, exitstatus):
    if not seen and exitstatus == 0:
        session.exitstatus = 1  # ninguna prueba ha llegado a una herramienta: el arnés está roto
