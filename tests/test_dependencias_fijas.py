"""Las dependencias de Python van fijas, también las indirectas (D-288)."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = re.compile(r"^([a-z0-9][a-z0-9._-]*)==([^ ;]+)")


def _name(text: str) -> str:
    return re.sub(r"[-_.]+", "-", re.split(r"[\[=<>!~; ]", text)[0]).lower()


def _pins() -> dict[str, str]:
    lines = (ROOT / "infra/constraints.txt").read_text(encoding="utf-8").splitlines()
    return {_name(m[1]): m[2] for m in map(PIN.match, lines) if m}


def test_constraints_match_pyproject():
    """Si falla: scripts/fijar_dependencias.sh."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pins = _pins()
    wanted = project["dependencies"] + [r for extra in project["optional-dependencies"].values() for r in extra]
    wrong = {r: pins.get(_name(r)) for r in wanted if "==" in r and pins.get(_name(r)) != re.split(r"[ ;]", r.split("==")[1])[0]}
    assert not wrong
    assert len(pins) > 150 and "av" not in pins  # PyAV nunca (D-111)


def test_images_and_ci_use_the_constraints():
    dockerfile = (ROOT / "workers/Dockerfile").read_text(encoding="utf-8")
    assert "UV_CONSTRAINT=/app/infra/constraints.txt" in dockerfile
    assert dockerfile.index("COPY infra/constraints.txt") < dockerfile.index("RUN uv pip install")
    assert "UV_CONSTRAINT: infra/constraints.txt" in (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "'infra/**'" in (ROOT / ".github/workflows/images.yml").read_text(encoding="utf-8")
