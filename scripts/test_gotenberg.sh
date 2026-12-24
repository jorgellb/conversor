#!/bin/sh
# Comprueba la imagen de Gotenberg (infra/gotenberg/Dockerfile): cada letra de infra/gotenberg/letras.conf se cambia por la suya
# y LibreOffice hace caso. Lo ejecuta images.yml antes de publicarla (D-388).
#
#   sh scripts/test_gotenberg.sh [imagen]
set -eu
IMAGE="${1:-conversor/gotenberg:dev}"
cd "$(dirname "$0")/.."
docker run --rm -i --network none -v "$PWD/infra/gotenberg/prueba.fodt:/muestra/prueba.fodt:ro" --entrypoint sh "$IMAGE" <<'DENTRO'
set -eu
failed=0
check() {  # letra pedida, letra esperada
  got="$(fc-match -f '%{family}' "$1")"
  case ",$got," in *",$2,"*) ;; *) echo "FALLA: «$1» da «$got» y no «$2»"; failed=1 ;; esac
  # Chromium incrusta las variables y las CFF como trazos sueltos («Type 3»).
  kind="$(fc-match -f '%{fontformat} %{variable}' "$1")"
  [ "$kind" = "TrueType False" ] || { echo "FALLA: «$1» es «$kind»"; failed=1; }
}
{
  sed -n 's|.*<family>\(.*\)</family><prefer><family>\(.*\)</family></prefer>.*|\1=\2|p' /etc/fonts/local.conf 2>/dev/null || true
  # Las que ya resolvía la imagen oficial, que no pueden cambiar.
  echo "Calibri=Carlito
Cambria=Caladea
Arial=Liberation Sans
Times New Roman=Liberation Serif
Courier New=Liberation Mono
sans-serif=Noto Sans"
  # Las que se añaden con su propio nombre.
  for name in Roboto "Open Sans" Lato Montserrat Inter Poppins Raleway Nunito Oswald "Playfair Display" Merriweather \
              "Source Sans Pro" "DM Sans" "Work Sans" "Bebas Neue" Inconsolata; do echo "$name=$name"; done
} > /tmp/pares
[ "$(wc -l < /tmp/pares)" -ge 60 ] || { echo "FALLA: falta letras.conf o no se entiende"; failed=1; }
while IFS='=' read -r asked wanted; do check "$asked" "$wanted"; done < /tmp/pares

soffice="$(command -v soffice || command -v libreoffice || ls /opt/libreoffice*/program/soffice /usr/lib/libreoffice/program/soffice 2>/dev/null | head -1)"
"$soffice" -env:UserInstallation=file:///tmp/perfil-prueba --headless --convert-to pdf --outdir /tmp /muestra/prueba.fodt >/dev/null 2>&1
for name in InterDocumento-Regular GelasioDocumento-Regular Carlito-Regular; do
  grep -qa "+$name" /tmp/prueba.pdf || { echo "FALLA: LibreOffice no ha usado $name"; failed=1; }
done
[ "$failed" = 0 ] && echo "Gotenberg: $(wc -l < /tmp/pares) letras comprobadas"
exit "$failed"
DENTRO
