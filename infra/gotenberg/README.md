# Gotenberg (12.2)

Dos instancias de una imagen propia, la oficial `gotenberg/gotenberg:8.40.0` más tipografías (`Dockerfile`, D-388); los flags van
en `command:` de cada Compose.

| Instancia | Recibe | Red | Flags de salida |
| --- | --- | --- | --- |
| `gotenberg` | archivos de usuarios (Office, HTML subido) | solo `internal` | `--chromium-deny-public-ips=true`, `--chromium-deny-private-ips=true`, `--libreoffice-deny-public-ips=true`, `--libreoffice-deny-private-ips=true` |
| `gotenbergweb` (web-a-pdf) | solo URL, nunca archivos | solo `webrender` (D-34) | `--chromium-proxy-server=http://egressweb:4750`, `--libreoffice-disable-routes=true` |

En las dos: `--api-download-from-deny-public-ips=true`, `--api-download-from-deny-private-ips=true`,
`--webhook-deny-public-ips=true` y `--webhook-deny-private-ips=true`. Desde la 8.32 los filtros de salida vienen
desactivados por defecto, así que no se pueden quitar. Comprueba los nombres al subir de versión
(`docker run --rm gotenberg/gotenberg:<versión> gotenberg --help`).

## Tipografías (D-388)

La imagen oficial solo trae Carlito, Caladea, Liberation, DejaVu y Noto: un documento en Aptos, la letra de Word desde 2023, salía
en Noto Sans, un 9 % más ancha, y cambiaba de número de páginas.

| Archivo | Qué hace |
| --- | --- |
| `letras.conf` | Con qué letra libre se sustituye cada una de Office, Windows o macOS (fontconfig; LibreOffice y Chromium la respetan) |
| `letras.sha256` | Las de Google que no están en Debian, con el commit de `google/fonts` y la suma de cada archivo |
| `letras.py` | Al construir: las descarga, comprueba la suma, pasa a TrueType las de Inter y URW, y hace las sustitutas «… Documento», con el alto de línea de la letra de Office |
| `../../scripts/test_gotenberg.sh` | Comprueba cada pareja dentro de la imagen y una conversión con LibreOffice; lo ejecuta `images.yml` |

Para añadir una de Google: su ruta y su suma en `letras.sha256`, siempre versiones fijas (Chromium incrusta las variables como
«Type 3»). Para sustituir otra: una línea en `letras.conf`; se elige por estilo y por ancho medio, midiendo la libre (D-388 y D-405). Al subir de
versión de Gotenberg cambia `GOTENBERG_IMAGE` en el `Dockerfile` y pasa `scripts/test_gotenberg.sh`.
