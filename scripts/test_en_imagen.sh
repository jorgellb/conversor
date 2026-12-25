#!/usr/bin/env bash
# Pasa las pruebas de las herramientas dentro de la imagen de su worker, con el mismo encierro que en Compose: sin red, raíz de
# solo lectura, sin privilegios y con usuario propio (D-376), y con su memoria (y 256 MB más, los de pytest), sus procesos y su /tmp (D-424): los lee de
# docker-compose.coolify.yml. Falla si falla una prueba o si el proceso muere.
# Uso: scripts/test_en_imagen.sh [-c] <imagen de un worker>… [-- argumentos de pytest]
#   -c  monta el código de esta copia encima del de la imagen (para probar cambios sin construirla).
# Las muestras se generan fuera (necesitan ffmpeg y LibreOffice, que no van en todas): MUESTRAS_DIR=<carpeta> si ya existen.
set -euo pipefail
cd "$(dirname "$0")/.."
code=(); images=(); extra=()
while [ $# -gt 0 ]; do
  case $1 in
    -c) code=(-v "$PWD/packages:/app/packages:ro" -v "$PWD/config:/app/config:ro"); shift;;
    --) shift; extra=("$@"); break;;
    *) images+=("$1"); shift;;
  esac
done
[ ${#images[@]} -gt 0 ] || { echo "Falta la imagen" >&2; exit 2; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# Solo para las pruebas: van detrás de las librerías de la imagen y las herramientas no pueden usarlas (tests/en_imagen.py).
libs="pytest respx pluggy iniconfig packaging pygments fpdf2 defusedxml fonttools python-docx python-pptx xlsxwriter openpyxl et-xmlfile"
libs+=" typing-extensions pikepdf img2pdf pypdfium2 pillow lxml numpy"
python3 -m pip install --quiet --target "$work/deps" --no-deps --only-binary=:all: --python-version 3.12 \
  -r <(grep -E "^($(tr ' ' '|' <<< "$libs"))==" infra/constraints.txt)
if [ -n "${MUESTRAS_DIR:-}" ]; then samples=$MUESTRAS_DIR; else
  samples=$work/muestras; mkdir "$samples"; "${PYTHON:-python3}" scripts/fixtures/generate.py "$samples" >/dev/null
  # La letra viaja con las muestras, como en el CI (images.yml): pocas imágenes la llevan.
  if [ -f /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf ]; then cp /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf "$samples/"; fi
fi
chmod -R a+rX "$work" "$samples"
# Sin argumentos, los archivos que ejecutan herramientas: los de la API, la cuenta o el cobro no dependen de la imagen.
[ ${#extra[@]} -gt 0 ] || mapfile -t extra < <(grep -lE "make_ctx|load_impl" tests/test_*.py)
# La memoria del worker que usa esa imagen; si hay dos (av y avheavy), la del mayor, que es quien hace lo pesado.
limit_of() {
  python3 - "$1" <<'PY'
import re, sys
PYTEST_MB = 256  # lo que ocupan pytest y las pruebas cargadas, que en el worker no están: medido en la imagen de la firma
text = open("docker-compose.coolify.yml", encoding="utf-8").read()
found = [int(n) * (1024 if unit == "g" else 1) for body in re.findall(r"^  worker\w+:\n(.*?)(?=^  \w|\Z)", text, re.S | re.M)
         if f"conversor-worker-{sys.argv[1]}:" in body for n, unit in re.findall(r"mem_limit: \$\{\w+:-(\d+)([mg])\}", body)]
print(f"{max(found) + PYTEST_MB}m")
PY
}
status=0
for image in "${images[@]}"; do
  group=$(sed -E 's#.*worker-([a-z]+).*#\1#' <<< "$image")
  memory=${MEMORIA:-$(limit_of "$group")}
  echo "== $group ($image, $memory)"
  docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true --pids-limit 256 \
    --memory "$memory" --memory-swap "$memory" --tmpfs /tmp:size=64m -v /srv/files \
    -v "$PWD:/repo:ro" -v "$work/deps:/deps:ro" -v "$samples:/muestras:ro" "${code[@]}" \
    -e "GRUPO_WORKER=$group" -e MUESTRAS_DIR=/muestras -e APP_ENV=development -e SERVICE_ROLE=test -e GOTENBERG_URL=http://gotenberg.test \
    -e PYTHONPATH=/app/packages/core:/app/packages/tools:/app/apps/api:/repo/tests -e DEPS_PRUEBAS=/deps -w /repo --entrypoint python "$image" \
    -X faulthandler -c 'import sys; sys.path.append("/deps"); import pytest; sys.exit(pytest.main(sys.argv[1:]))' -c /dev/null --rootdir /repo --confcutdir /repo -p en_imagen -p no:cacheprovider -q --no-header --tb=short \
    -W ignore --basetemp /srv/files/pt "${extra[@]}" || {
    [ $? -eq 137 ] && echo "Muerto a la fuerza: seguramente no le ha bastado la memoria ($memory)"
    status=1; echo "FALLA $image"; }
done
exit $status
