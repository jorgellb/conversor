"""scripts/check_images.sh: una imagen que no se puede mirar no está bien, y se espera a que el registro la sirva (D-374)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts/check_images.sh"
DOCKER = """#!/bin/sh
echo "$1" >> "$LOG"
case "$1" in
  image) exit 1 ;;
  pull) [ "$(grep -c pull "$LOG")" -ge "$PULL_AT" ] || { echo "manifest unknown" >&2; exit 1; } ;;
  run) [ -z "$RUN_FAILS" ] || exit 125; printf "%s" "$FOUND" ;;
esac
"""


@pytest.fixture()
def check(tmp_path):
    (tmp_path / "docker").write_text(DOCKER)
    (tmp_path / "docker").chmod(0o755)

    def go(pull_at: int = 1, **env: str) -> tuple[int, str]:
        env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "LOG": str(tmp_path / "log"), "PULL_AT": str(pull_at), "CHECK_IMAGES_WAIT": "0", **env}
        res = subprocess.run(["bash", str(SCRIPT), "ghcr.io/x/conversor-api:sha-1"], env=env, capture_output=True, text=True, timeout=60)
        return res.returncode, res.stdout

    return go


def test_waits_for_the_registry(check):
    assert check(pull_at=4) == (0, "OK ghcr.io/x/conversor-api:sha-1\n")


@pytest.mark.parametrize("trouble", [{"pull_at": 99}, {"RUN_FAILS": "1"}])
def test_an_image_that_cannot_be_checked_fails(check, trouble):
    code, out = check(**trouble)
    assert code == 1 and "NO SE HA PODIDO COMPROBAR" in out and "OK" not in out


def test_forbidden_content_still_fails(check):
    code, out = check(FOUND="/usr/bin/gs")
    assert code == 1 and "PROHIBIDO" in out and "/usr/bin/gs" in out
