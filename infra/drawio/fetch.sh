#!/bin/sh
# Lo que hace falta para dibujar diagramas de draw.io sin red (D-227 y D-404), de jgraph/drawio (Apache-2.0): el visor, las
# formas (AWS, Cisco, Citrix…), MathJax para las fórmulas y los iconos de `img/` (Azure, IBM, SAP…), que el visor pediría a su web.
# Uso: fetch.sh <directorio destino>. Un solo archivo de la versión fijada, del que se guardan unos 18 MB; la huella es la de
# todo lo guardado. Con Python, porque la imagen de workeroffice no lleva curl. Al cambiar de versión, imprime la nueva huella.
set -eu
VERSION=v32.6.10
SHA256=38a22b4f044b0109e40d244a9739329bc46632414180708378508ca2cf05f8c5
python3 - "$1" "$VERSION" "$SHA256" <<'PY'
import hashlib
import pathlib
import sys
import tarfile
import time
import urllib.request

out, version, expected = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
WANTED = {"js/viewer-static.min.js", "js/stencils.min.js", "math4/es5/drawio-mathjax.min.js"}


def fetch():
    found = {}
    with urllib.request.urlopen(f"https://codeload.github.com/jgraph/drawio/tar.gz/refs/tags/{version}", timeout=120) as r:
        with tarfile.open(fileobj=r, mode="r|gz") as tar:
            for member in tar:
                name = member.name.partition("/src/main/webapp/")[2]
                if member.isfile() and ".." not in name and (name in WANTED or name.startswith("img/")):
                    found[name if name.startswith("img/") else name.rsplit("/", 1)[-1]] = tar.extractfile(member).read()
    return found


for attempt in range(5):
    try:
        files = fetch()
        break
    except (OSError, tarfile.TarError) as exc:
        print(f"drawio: {exc}; se reintenta", file=sys.stderr)
        time.sleep(5 * (attempt + 1))
else:
    sys.exit("drawio: no se ha podido descargar")
total = hashlib.sha256()
for name in sorted(files):
    total.update(f"{name} {hashlib.sha256(files[name]).hexdigest()}\n".encode())
if total.hexdigest() != expected:
    sys.exit(f"drawio: la huella no coincide: {total.hexdigest()}")
for name, data in files.items():
    path = out / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
print(f"drawio {version}: {len(files)} archivos, {sum(map(len, files.values())) / 1e6:.0f} MB")
PY
