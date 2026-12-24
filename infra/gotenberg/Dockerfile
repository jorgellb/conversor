# Gotenberg con las tipografías que piden los documentos de verdad (D-388). Las de Office y Windows no son libres: se sustituyen
# por otras libres de las mismas medidas (letras.conf), y se añaden las de Google más usadas en presentaciones. Son OFL,
# Apache 2.0, GPL (Liberation Narrow) o AGPL (URW), estas dos con excepción para tipografías; sus licencias van en la imagen.
ARG GOTENBERG_IMAGE=gotenberg/gotenberg:8.40.0

FROM ${GOTENBERG_IMAGE} AS letras
USER root
RUN apt-get update && apt-get install -y --no-install-recommends python3-fonttools fonts-inter fonts-urw-base35 fonts-dejavu-extra
COPY infra/gotenberg/letras.py infra/gotenberg/letras.sha256 /tmp/
# De URW, solo cuatro familias: el paquete entero trae también Nimbus, que se pondría por delante de Liberation.
RUN python3 /tmp/letras.py /tmp/letras.sha256 /letras \
 && cp /usr/share/doc/fonts-inter/copyright /letras/inter/ && cp /usr/share/doc/fonts-urw-base35/copyright /letras/urw/ \
 && cp /usr/share/doc/fonts-dejavu-extra/copyright /letras/dejavu/ && cp /usr/share/doc/fonts-noto-core/copyright /letras/noto/

FROM ${GOTENBERG_IMAGE}
USER root
RUN apt-get update && apt-get install -y --no-install-recommends fonts-roboto-unhinted fonts-open-sans fonts-lato \
      fonts-liberation-sans-narrow \
 && rm -rf /var/lib/apt/lists/*
COPY --from=letras /letras /usr/local/share/fonts/conversor
COPY infra/gotenberg/letras.conf /etc/fonts/local.conf
RUN fc-cache -f
USER gotenberg
