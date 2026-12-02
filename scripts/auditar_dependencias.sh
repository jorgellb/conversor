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
uvx --from pip-audit==2.10.1 pip-audit --no-deps --disable-pip --progress-spinner off -r "$tmp"
