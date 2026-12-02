#!/usr/bin/env bash
# Instala paquetes de Ubuntu en la CI sin quedarse colgado en un espejo lento (D-290).
#
# Un espejo que va a 65 kB/s no da error: apt espera. Dos veces se comió los 45 minutos del trabajo. Aquí cada espejo tiene
# APT_LIMITE segundos para el índice y otros tantos para la descarga; si no llega, se pasa al siguiente y los .deb ya
# bajados se quedan en /var/cache/apt/archives. Lo normal son 600 MB en 72 s.
#
# Uso: scripts/apt_ci.sh paquete [paquete…]
set -euo pipefail
[ $# -gt 0 ] || { echo "uso: $0 paquete [paquete…]" >&2; exit 2; }
limite="${APT_LIMITE:-420}"

sudo tee /etc/apt/apt.conf.d/80-reintentos >/dev/null <<'EOF'
Acquire::Retries "5";
Acquire::http::Timeout "30";
Acquire::https::Timeout "30";
EOF

# Los runners de GitHub ponen el espejo en apt-mirrors.txt (URIs: mirror+file:…), no en ubuntu.sources.
mapfile -t fuentes < <(ls /etc/apt/apt-mirrors.txt /etc/apt/sources.list /etc/apt/sources.list.d/*.sources \
  /etc/apt/sources.list.d/*.list 2>/dev/null || true)
actual=""
[ ${#fuentes[@]} -eq 0 ] || actual="$(grep -ohE 'http://[a-z0-9.-]*archive\.ubuntu\.com/ubuntu' "${fuentes[@]}" | head -n1 || true)"

for siguiente in "" "http://archive.ubuntu.com/ubuntu" "http://mirrors.edge.kernel.org/ubuntu"; do
  if [ -n "$siguiente" ]; then
    if [ -z "$actual" ]; then echo "::warning::No encuentro el espejo de Ubuntu en ${fuentes[*]}"; break; fi
    [ "$actual" != "$siguiente" ] || continue
    echo "::warning::$actual no terminó en ${limite} s; sigo con $siguiente"
    sudo sed -i "s#${actual}#${siguiente}#g" "${fuentes[@]}"
    actual="$siguiente"
  fi
  if timeout "$limite" sudo apt-get update -q \
    && timeout "$limite" sudo apt-get install -y -q --no-install-recommends --download-only "$@"; then
    sudo apt-get install -y --no-install-recommends "$@"
    exit 0
  fi
done
echo "::error::No se pudieron descargar los paquetes de ningún espejo"
exit 1
