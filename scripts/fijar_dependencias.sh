#!/usr/bin/env bash
# Fija también las dependencias indirectas de Python (D-288): una sola resolución para las imágenes y la CI. Hay que pasarlo al
# cambiar pyproject.toml y, de vez en cuando, con --upgrade para traer las versiones nuevas. Necesita uv.
set -euo pipefail
cd "$(dirname "$0")/.."
out=infra/constraints.txt
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
# Sin --upgrade, uv respeta las versiones que ya están en el archivo de salida.
if [ "${1:-}" != --upgrade ] && [ -f "$out" ]; then cp "$out" "$tmp"; fi
extras=()
for extra in pdf office ocr media convert av ai sign utils mesh cad dev; do extras+=(--extra "$extra"); done
uv pip compile pyproject.toml "${extras[@]}" --override infra/uv-overrides.txt --python-version 3.12 \
  --python-platform x86_64-manylinux_2_36 --no-header --no-annotate -q -o "$tmp" < /dev/null
{
  echo "# Generado con scripts/fijar_dependencias.sh: no se edita a mano. Lo leen las imágenes y la CI (UV_CONSTRAINT)."
  grep -v '^#' "$tmp"
} > "$out"
