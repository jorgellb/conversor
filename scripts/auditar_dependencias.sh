#!/usr/bin/env bash
# Vulnerabilidades conocidas de lo que se instala (D-288): npm de producción y todas las versiones fijadas de Python.
# Necesita npm y uv. Termina con error si hay alguna.
set -euo pipefail
cd "$(dirname "$0")/.."
npm audit --omit=dev --audit-level=moderate
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT
# pyassimp se queda fuera: sus avisos son de la biblioteca assimp y de lectores (MD5, MDL, AC3D, ASE…) que la imagen no
# compila; solo lleva FBX, DAE y 3DS, en un proceso aislado (D-269 y D-288). Hay que revisarlo a mano al cambiar assimp.
grep -vE '^(#|pyassimp==)' infra/constraints.txt > "$tmp"
# CVE-2026-137940 (Pillow 13.0.0, sin versión corregida el 2026-12-23): ImageMath se cae al dividir enteros entre -1. Aquí no
# se usa, y psd-tools divide con decimales y entre 1 o más (D-360). Solo vale para esa versión y mientras siga sin usarse.
ignore=()
if grep -qx 'pillow==13.0.0' infra/constraints.txt; then
  if grep -rlw ImageMath packages apps workers --include='*.py' --exclude-dir=node_modules; then
    echo "ImageMath de Pillow 13.0.0 es vulnerable (CVE-2026-137940): no lo uses hasta que haya versión corregida" >&2
    exit 1
  fi
  ignore=(--ignore-vuln CVE-2026-137940)
fi
uvx --from pip-audit==2.10.1 pip-audit --no-deps --disable-pip --progress-spinner off "${ignore[@]}" -r "$tmp"
