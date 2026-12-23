#!/usr/bin/env bash
# Falla si alguna imagen contiene Ghostscript, MuPDF (mutool), PyMuPDF, PyAV, libx264/libx265 (11, D-49 y D-111) o los
# paquetes de Python que cargarían espeak-ng (GPL) dentro del proceso: misaki, phonemizer, kokoro y kokoro-onnx (D-167).
# Además, en las de los workers, comprueba que se puede cargar cada herramienta de su grupo: en la CI de pruebas están todas las
# librerías juntas y no se vio que las 61 de 3D y CAD no arrancaban en su imagen (D-285).
# Uso: scripts/check_images.sh ghcr.io/propietario/conversor-api:TAG [más imágenes…]
set -euo pipefail
status=0
probe='for b in gs gsc gsx mutool; do command -v "$b" 2>/dev/null; done
if command -v python3 >/dev/null 2>&1; then
  python3 - <<"PY" 2>/dev/null || true
import importlib.util
for mod in ("fitz", "pymupdf", "av", "misaki", "phonemizer", "kokoro", "kokoro_onnx", "espeakng_loader"):
    if importlib.util.find_spec(mod):
        print("python:" + mod)
PY
fi
find / -xdev \( -name "libx264*" -o -name "libx265*" \) -print 2>/dev/null | sed "s/^/biblioteca: /"'
load='import importlib, os, sys
from core.registry import load_impl, load_registry
group = os.environ["GROUP"]
specs = [s for s in load_registry().specs if s.impl and s.worker_group == group]
bad = []
for spec in specs:
    try:
        load_impl(spec)
    except Exception as exc:
        bad.append(f"{spec.slug_es}: {type(exc).__name__}: {exc}")
print("\n".join(bad))
print(f"cargadas {len(specs) - len(bad)} de {len(specs)}", file=sys.stderr)
sys.exit(1 if bad or not specs else 0)'
# Recién subida, el registro puede tardar unos segundos en servirla («manifest unknown»).
fetch() {
  local try
  for try in 1 2 3 4 5 6; do
    docker image inspect "$1" >/dev/null 2>&1 && return 0
    docker pull --quiet "$1" >/dev/null && return 0
    [ "$try" = 6 ] || sleep "${CHECK_IMAGES_WAIT:-10}"
  done
  return 1
}
for image in "$@"; do
  # Una imagen que no se ha podido mirar no está bien: antes salía «OK» si `docker run` fallaba.
  if ! fetch "$image" || ! found=$(docker run --rm --network none --entrypoint sh "$image" -c "$probe"); then
    echo "NO SE HA PODIDO COMPROBAR $image"
    status=1
    continue
  fi
  if [ -n "$found" ]; then
    echo "PROHIBIDO en $image:"
    echo "$found"
    status=1
  else
    echo "OK $image"
  fi
  case "$image" in
    *conversor-worker-*)
      group="${image##*conversor-worker-}"
      group="${group%%[:@]*}"
      if ! docker run --rm --network none -e "GROUP=$group" --entrypoint python "$image" -W ignore -c "$load"; then
        echo "HERRAMIENTAS QUE NO CARGAN en $image"
        status=1
      fi
      ;;
  esac
done
exit $status
