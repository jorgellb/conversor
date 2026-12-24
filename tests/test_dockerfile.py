"""Paquetes de Debian que no pueden entrar en ninguna imagen (11, D-49, D-111 y D-267).

``scripts/check_images.sh`` lo comprueba sobre las imágenes construidas; esto lo adelanta sobre el Dockerfile, sin
Docker. pst-utils depende de libgd3, que trae libheif1 y con ella libx265 (GPL): de pst-utils solo se copia readpst.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANNED = {"pst-utils", "libgd3", "libheif1", "libheif-dev", "libx264-dev", "libx265-dev", "ghostscript", "mupdf-tools",
          "ffmpeg", "libavcodec-dev", "python3-fitz", "python3-pymupdf"}
BANNED_PREFIX = ("libx264-", "libx265-", "libavcodec", "libgs10", "libgs-")  # libgs es Ghostscript; libgsf no


def _installed(dockerfile: str) -> set[str]:
    text = re.sub(r"\\\n", " ", dockerfile)
    pkgs: set[str] = set()
    for m in re.finditer(r"apt-get install ([^&;]+)", text):
        pkgs |= {w for w in m.group(1).split() if not w.startswith("-") and not w.startswith("$")}
    return pkgs


def test_no_banned_debian_packages_are_installed():
    pkgs = set()
    for f in ("workers/Dockerfile", "apps/web/Dockerfile"):
        pkgs |= _installed((ROOT / f).read_text(encoding="utf-8"))
    assert "libpst4" in pkgs and "djvulibre-bin" in pkgs  # el analizador ve los paquetes de verdad
    bad = sorted(p for p in pkgs if p in BANNED or p.startswith(BANNED_PREFIX))
    assert bad == []


def test_readpst_comes_alone_from_its_own_stage():
    text = (ROOT / "workers/Dockerfile").read_text(encoding="utf-8")
    assert "apt-get download pst-utils" in text and "COPY --from=readpst /out/readpst /usr/bin/readpst" in text


def test_build_downloads_survive_a_network_cut():
    """Cada descarga de curl al construir las imágenes y en la CI reintenta (D-307), también tras un corte a medias (sin
    `--retry-all-errors`, un error 92 de HTTP/2 al bajar Kokoro dejó la CI sin pasar las pruebas), y la precarga de Tectonic, que baja paquetes de
    LaTeX de la red al compilar, rehace cada compilación con lo ya bajado en vez de tumbar la imagen (D-320)."""
    files = [ROOT / "workers/Dockerfile", ROOT / "apps/web/Dockerfile", *sorted((ROOT / "infra").glob("*/fetch*.sh")),
             *sorted((ROOT / ".github/workflows").glob("*.yml"))]
    calls = []
    for f in files:
        text = re.sub(r"\\\n", " ", f.read_text(encoding="utf-8"))
        calls += [(f"{f.parent.name}/{f.name}", m.group(0)) for m in re.finditer(r"\bcurl\s+-[^\n&|;]*", text)
                  if "http://127.0.0.1" not in m.group(0)]  # en la CI, esperar a un servicio local no es una descarga
    assert {"tectonic/fetch.sh", "kokoro/fetch-model.sh", "workflows/ci.yml"} <= {name for name, _ in calls} and len(calls) >= 10  # el analizador ve las descargas
    assert [c for c in calls if "--retry " not in c[1] or "--retry-all-errors" not in c[1]] == []
    precarga = (ROOT / "infra/tectonic/precarga.sh").read_text(encoding="utf-8")
    compiles = [line.strip() for line in precarga.splitlines() if '"$exe" -X compile' in line]
    online = [line for line in compiles if "--only-cached" not in line]
    assert len(online) >= 2 and all(line.startswith('retry "$exe"') for line in online)


def test_every_docling_suite_runs_in_ci():
    """El job python no instala Docling: lo que se omite sin él tiene que estar en el job docling, o no se prueba en ningún sitio."""
    job = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8").split("\n  docling:\n", 1)[1].split("\n  web:\n", 1)[0]
    need = {f"tests/{f.name}" for f in (ROOT / "tests").glob("test_*.py") if re.search(r"""importorskip\(["']docling""", f.read_text(encoding="utf-8"))}
    assert "tests/test_desde_pdf_docling.py" in need and f"tests/{Path(__file__).name}" not in need
    assert sorted(f for f in need if f not in job) == []


def test_the_cad_image_has_the_library_that_ships_with_openscad():
    """Con --no-install-recommends, Debian deja fuera MCAD, y los modelos que la incluyen fallarían."""
    text = (Path(__file__).resolve().parents[1] / "workers" / "Dockerfile").read_text(encoding="utf-8")
    stage = text.split("FROM base AS worker-cad", 1)[1].split("\nFROM ", 1)[0]
    assert re.search(r"apt-get install [^\n]*\bopenscad openscad-mcad\b", stage)
