# Cierre operativo de F1 (1.3 y 13.3)

Marca cada punto en el VPS. Lo que no se pueda hacer queda como pendiente en `PROGRESS.md`.

## Antes del primer despliegue

- [x] Fijar `FFMPEG_BUILD` en `workers/Dockerfile` a un autobuild de BtbN con fecha y comprobar su SHA-256 (D-13):
      `autobuild-2026-10-31-12-59`, FFmpeg n8.1.3-27 LGPL, con `FFMPEG_SHA256` (D-137).
- [ ] Construir `worker-av` en la CI de imágenes con ese FFmpeg 8.1 (`sha256sum -c` y la comprobación de
      `--enable-gpl` pasan) y repetir el audio de F5 (`tests/test_audio_f5.py`) con ese binario; guardar una copia del
      archivo de BtbN (por ejemplo, como recurso de una publicación propia) por si BtbN lo retira.
      2026-11-26 (D-269): `images.yml` construye `worker-av` (FFmpeg n8.1.3, sin `--enable-gpl`) y
      `tests/test_audio_f5.py` pasa entero (11 de 11) dentro de la imagen con ese binario. **Queda (propietario):** la
      copia del archivo de BtbN; publicarla redistribuye FFmpeg (LGPL) y obliga a ofrecer su código fuente.
- [ ] Perfil de memoria y CPU: en un VPS de 16 vCPU y 64 GB, pegar en Coolify las variables de
      `python scripts/gen_coolify_compose.py --profile 16` (`docs/OPERATIONS.md`, D-138); `--validate` (`docker compose
      config`) pasa en la CI con las variables `${MEM_*}` y `${CPUS_*}`.
- [ ] **Propietario:** decidir si se añaden equivalentes de «Print PDF as poster» y «OFD to PDF» de PDF24, que no están
      en la especificación (tabla de paridad de `docs/TOOLS.md`, D-139).
- [x] Revisar la ficha de licencia de los modelos que descarga `docling-tools` en `worker-convert`. Hecho el 2026-11-26
      (D-269): Apache-2.0, MIT y CDLA-Permissive-2.0, todas permisivas; detalle en `docs/LICENSES.md`.
- [ ] Smokescreen ya no viene de `ghcr.io/stripe/smokescreen` (esa imagen no existe): `images.yml` compila `infra/smokescreen/Dockerfile` desde la etiqueta v0.1.0 y publica `ghcr.io/<propietario>/conversor-smokescreen` (D-155). Comprobar en el primer despliegue que `egressweb` y `egressai` arrancan con esa imagen y que web-a-pdf sale a internet y no llega a una IP privada (D-30).
- [ ] Contenido propio de cada página revisado por muestreo y marcado con `reviewed: true` en `apps/web/content/` (7.22).
- [ ] Textos de las páginas índice revisados (título, descripción e introducción de conversor-pdf, crear-pdf y
      convertir-archivo, en `apps/web/messages/`): se indexan y están en el sitemap sin pasar por `reviewed` (D-117 y D-118).
- [ ] Datos del titular en los textos legales (`apps/web/src/components/legal.ts`) revisados por un profesional.
- [ ] PayPal (D-273): aplicación REST en *Sandbox* y después en *Live*, `PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET` y el
      webhook con sus cuatro eventos (`DEPLOY.md`, sección 11) en `PAYPAL_WEBHOOK_ID`.
- [ ] Datos del emisor de las facturas (autónomo) en `INVOICE_ISSUER_NAME`, `INVOICE_ISSUER_TAX_ID`,
      `INVOICE_ISSUER_ADDRESS` e `INVOICE_ISSUER_EMAIL`, y una factura de prueba revisada por el asesor.
- [ ] VERI*FACTU antes de julio de 2027 (autónomos): envío de los registros de alta y anulación a la AEAT con el
      certificado del emisor y `VERIFACTU_QR_URL` con el cotejo de producción. La huella encadenada ya se guarda (D-273).
- [ ] IA (F3): cuenta de OpenRouter según `OPERATIONS.md` (decidir la compra única de 10 créditos, 0.1; privacidad sin
      entrenar ni publicar), `OPENROUTER_API_KEY` solo en `workerai`, y comprobar en el panel (IA) que hay modelos tras el
      descubrimiento y que la reconciliación muestra `free_model_daily_requests`. Cierre técnico de F3: una tarea real de
      resumir-pdf registrada en `ai_requests` con el modelo usado.
- [ ] Lote D de F3 con la pila completa: pdf-a-audio en `workeravheavy` con un PDF real en inglés de unas 20 páginas
      (MP3 que se oye bien, sin cabeceras ni números de página, `ffprobe` con códec mp3 y la duración de la nota) y con
      un escaneo (pasa por `workerocr` y vuelve a `av.heavy`); la imagen `worker-av` con espeak-ng, el modelo de Kokoro en
      `/opt/models/kokoro` (SHA-256 de `infra/kokoro/fetch-model.sh`) y sin misaki, phonemizer ni kokoro
      (`scripts/check_images.sh`); `workeravheavy` sin reinicios por memoria con faster-whisper y Kokoro cargados a la vez
      (3 GB); la API rechaza un documento de más de 20.000 caracteres con la cuenta gratuita sin contar la tarea (D-169).
- [ ] Lote E de F3 con la pila completa: traducir-subtitulos con un SRT real de una película (unos 1.500 subtítulos:
      varias peticiones, tiempos idénticos al original, el resultado se abre en VLC como `<nombre>.es.srt`) y con un vídeo
      MP4 (pasa de `ai` a `workeravheavy` y vuelve); resumir-reunion con una grabación real de 30 a 60 minutos con varias
      voces (acta coherente con decisiones y tareas, en DOCX y en Markdown) y otra de más de 4 h con Pro (falla antes de
      transcribir y pide un tramo); `workeravheavy` lee los límites `AI_*` y `LLM_*` del Compose de Coolify y no tiene
      `OPENROUTER_API_KEY` (D-176); las peticiones de cada tarea aparecen en `ai_requests` y las reservas sin usar vuelven.
- [ ] **Escucha de la voz española de Kokoro (6.4)**: generar con `TTS_VOICE_ES=ef_dora` en un entorno de prueba (o con
      `python scripts/fixtures/lectura_pdf.py --voz es "<texto>" salida.ogg`) unos párrafos reales con números, fechas,
      siglas y palabras en inglés, con ef_dora y em_alex; si se aceptan, poner `TTS_VOICE_ES=ef_dora` en Coolify (API y
      `workeravheavy`). Hasta entonces la lectura en español está apagada (D-170).
- [ ] Lote C de F3 con la pila completa: imagen-a-texto en `workerocr` con una foto real de un documento (TXT, Word y
      PDF buscable); imagen-a-excel con una captura de una hoja de cálculo (termina en `workerconvert` y la petición
      reservada vuelve, D-160) y con una tabla escrita a mano (pasa a `workerai`); ticket-a-excel con 3 tickets reales en
      papel térmico (una petición por ticket en `ai_requests` y la columna «Cuadra» correcta, D-163). `workerconvert` y
      `workerocr` sin reinicios por memoria y la imagen `worker-ai` con openpyxl.
- [ ] Revisión de la IA por un especialista en protección de datos (aviso, política de privacidad y EIPD de `LEGAL.md`)
      antes de anunciar las herramientas de IA.
- [ ] SMTP con SPF, DKIM y DMARC en el dominio de `MAIL_FROM`.
- [ ] Repositorio remoto de restic y su contraseña (`BACKUP_RESTIC_REPOSITORY`, `BACKUP_RESTIC_PASSWORD`).
- [ ] Si se activan Google Drive o Dropbox (`GDRIVE_ENABLED`, `DROPBOX_ENABLED`): cliente OAuth web con el dominio como
      origen de JavaScript, clave de API limitada a Google Picker API y Drive API activada (`GOOGLE_PICKER_CLIENT_ID`,
      `GOOGLE_PICKER_API_KEY`); app de Dropbox con el dominio en «Chooser/Saver domains» (`DROPBOX_APP_KEY`). El WAF no
      debe bloquear a los servidores de Dropbox cuando descargan de `files.` (D-36).
- [ ] Si se activa OneDrive (`ONEDRIVE_ENABLED`, D-298): aplicación en Microsoft Entra («Cuentas en cualquier directorio
      y cuentas personales»), plataforma «Aplicación de página única» con `https://<dominio>/onedrive.html` como URI de
      redirección, y su identificador en `ONEDRIVE_CLIENT_ID`. **Sin probar con una cuenta real**: hay que abrir un archivo
      de una cuenta personal y de una de empresa y mirar en la consola que la CSP no bloquea la descarga (si la bloquea,
      el archivo llega igual por la API, más despacio; los servidores que falten se añaden en `CLOUD_CSP.onedrive`). Con
      él activo, añadir Microsoft a la lista de proveedores de la política de privacidad.
- [ ] Añadir desde un enlace (`IMPORT_URL_ENABLED`, encendido de serie, D-298): desde una herramienta, un enlace público
      a un PDF entra en la lista; `http://169.254.169.254/` y un nombre que resuelva a una IP privada dan «No se ha
      podido abrir esa dirección» (los niega `egressweb`); en los logs de la API solo sale el servidor, nunca la dirección.
- [x] Confirmar que existe la versión de libheif fijada en `workers/Dockerfile` (`LIBHEIF_VERSION`, 1.19.8), que la
      etapa `libheif-build` compila y que `ldd /usr/local/bin/heif-dec` en `worker-media` no muestra x265 (D-49).
      Hecho el 2026-11-26 (D-269): `images.yml` la construye, `heif-dec --version` da 1.19.8 y `ldd` no muestra x265 ni
      bibliotecas sin encontrar.
- [ ] `HEVC_DECODE_ENABLED` sigue apagado hasta la revisión legal anotada en `docs/LEGAL.md` (también apaga heic-a-jpg y
      heic-a-png).
- [ ] **Propietario:** confirmar el modelo de quitar-fondo. Por defecto u2net (pesos del repositorio U-2-Net, con LICENSE
      Apache-2.0). isnet-general-use solo tras revisar su licencia (el repositorio DIS no tiene archivo de licencia y su
      conjunto de datos tiene condiciones propias, D-96); para cambiarlo, construir `worker-media` con
      `--build-arg REMBG_MODEL=isnet-general-use --build-arg REMBG_MODEL_SHA256=60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a`
      y poner `REMBG_MODEL=isnet-general-use` en `workermedia`. Nunca bria-rmbg.
- [x] La imagen `worker-ocr` instala veraPDF 1.30.3 con `infra/verapdf/auto-install.xml` (nombres de los paquetes de
      IzPack incluidos) y `verapdf --version` responde; el paso de la CI que lo instala pasa y
      `test_real_verapdf_accepts_the_pdfa_we_produce` no se omite (D-63).
      Hecho el 2026-11-26 (D-269): `images.yml` la construye, `verapdf --version` da 1.30.3 y en la CI (`pytest -rs`) la prueba no se omite y pasa.

- [ ] Sello de la plataforma (10, D-188): el propietario elige el certificado del sello y la TSA (0.1), inicializa el
      token en el volumen `softhsm` de `workersign` (`softhsm2-util --init-token --free --label conversor-sello`),
      importa la clave con la etiqueta `sello` y deja la cadena en PEM en `/var/lib/softhsm/sello.pem`
      (`SIGN_CERT_PATH`, del sello a la raíz, que tiene que estar); fija `SIGN_PKCS11_PIN`, `TSA_URL` (y `TSA_TRUST_ROOTS` si la TSA no envía su raíz) y `SEAL_ACCOUNT_DAILY_LIMIT` en Coolify y pone la misma cadena en
      `SIGN_VERIFY_EXTRA_ROOTS` de `workersignverify` (el PEM en la propia variable). Nunca el token de desarrollo.

## Tras el despliegue

- [ ] Todos los healthchecks en verde en Coolify.
- [ ] La vista *Deployable Compose* conserva `runtime`, `read_only`, `cap_drop`, límites, `memswap_limit` y la red `internal`.
- [ ] Desde cada worker y desde `gotenberg`, `python -c "import urllib.request; urllib.request.urlopen('https://example.com', timeout=5)"` (o `curl`) falla.
- [ ] Desde `workeroffice`, la misma petición con `HTTPS_PROXY=http://egressweb:4750` sale, y hacia `http://10.0.0.1/` o `http://169.254.169.254/` la niega `egressweb`.
- [ ] `web-a-pdf` con una página pública y con un enlace a un PDF devuelve el PDF; con `http://127.0.0.1/` la API responde `INVALID_OPTIONS`.
- [ ] `gotenbergweb` no responde desde `api` ni desde los workers que no son `workeroffice` (solo está en `webrender`).
- [ ] `GET https://api.{{DOMINIO}}/readyz` responde 200 con `{"ok": true}` y nada más: en producción eso ya incluye que `api`
      no ve secretos que no le tocan (si no, 503 y el motivo en el log de `api`, «/readyz: no listo»). En la terminal de
      `apiint`, `python -c "import httpx; print(httpx.get('http://127.0.0.1:8001/readyz').text)"` da el detalle, con
      `secrets: ok`, el disco, las colas, Gotenberg y `pg_dump`.
- [ ] Una descarga con el token cambiado devuelve 403 y `files.` envía las cabeceras de 4.4.
- [ ] `workersignverify` descarga la lista de confianza de la UE al arrancar: en su log, «lista de confianza de la UE
      actualizada» con unos 30 países, y `/srv/eutl/actual.json` existe; verificar-firmas-pdf con un PDF firmado con un
      certificado cualificado (por ejemplo, del DNIe o de la FNMT) sale «Cualificada» con el prestador y el país (D-185).
- [ ] Con `TOOL_FIRMAR_PDF_ENABLED=true` (hasta F4-B), firmar-pdf con una cuenta devuelve el PDF sellado en B-T y
      verificar-firmas-pdf lo da como «Sello de la plataforma (no cualificado)» con la fecha de la TSA; con B-LT, nivel
      B-LT; y `seal_signatures` tiene una fila por sello.
- [ ] `workerutils` arranca KoSIT antes que Celery (en su log, «Daemon started») y validar-factura-electronica con una
      factura UBL o XRechnung real del propietario da su escenario y, con un error introducido, la regla y su
      explicación (D-191); una Facturae firmada real (AutoFirma o FNMT) sale «Firma XAdES íntegra» y, tocada, «no es válida»
      (las pruebas solo tienen firmas hechas aquí, D-193); y factura-electronica-a-pdf da un PDF/A-3b que veraPDF acepta
      con el XML dentro (D-192).
- [ ] firmar-pdf con un certificado propio real (FNMT o de empresa, .p12 exportado con AES): la página lo abre, la firma sale
      PAdES B-T y Adobe Acrobat Reader y verificar-firmas-pdf la dan por buena con la identidad del titular (D-199).
- [ ] solicitar-firmas con la pila real (F4-C2): la invitación, el código y el correo final llegan (SPF/DKIM del
      dominio) sin ir a spam; el firmante firma desde el móvil; el documento final pasa por verificar-firmas-pdf y por
      Adobe Reader con las firmas válidas; beat avanza una solicitud con la página cerrada. Revisar con el asesor el
      consentimiento y la conservación de la auditoría (LEGAL).
- [ ] crear-factura-electronica con un certificado real (FNMT o de empresa, RSA): el Facturae firmado en el navegador pasa
      el validador de facturae.gob.es y FACe lo acepta (con los códigos DIR3 que pida la Administración destinataria).
- [ ] Confirmar con OpenPeppol las condiciones de redistribución del Schematron de Peppol BIS 3.0 dentro de la imagen worker-utils (su repositorio no declara licencia; D-191 y LICENSES).
- [ ] Con «Comprobar la revocación en línea», un PDF firmado con un certificado de la FNMT consulta su OCSP por `egressweb`
      (en el log de Smokescreen) y el informe dice «Comprobada en línea».
- [ ] `upload.` y `files.` responden a través del proxy de Coolify (los dos servicios solo están en `internal` más la red que
      añade Coolify; D-181) y una subida de prueba llega a tusd.
- [ ] Los logs de `beat` (en JSON) muestran `beat: Starting...` y `cleanup_expired: {...}` cada 5 minutos, sin
      `permission denied` (D-181).
- [ ] Un anónimo puede comprimir un PDF y la tercera tarea pesada del día devuelve `QUOTA_EXCEEDED`.
- [ ] Pago de prueba con PayPal *Sandbox* (cuenta y tarjeta): pase activo 24 h, factura en la cuenta y en el correo, el
      aviso de PayPal llega una sola vez, y una devolución desde el panel retira el pase y emite la rectificativa.
- [ ] «Enviar por correo» con una cuenta gratuita (solo a sí misma) y otra Pro (3 destinatarios): llega el enlace, descarga
      durante 24 horas y después responde 403; el correo pasa SPF, DKIM y DMARC.
- [ ] Con Google Drive y Dropbox activados: abrir un PDF desde cada uno y guardar un resultado en cada uno.
- [ ] Copia ejecutada por la tarea de Coolify, subida con restic, y restauración probada en una base vacía.
- [ ] `CF-Connecting-IP` falsificado contra la IP del origen: ignorado (los puertos 80/443 solo aceptan Cloudflare).
- [ ] Lighthouse móvil ≥ 90 en rendimiento y accesibilidad en la portada y en `comprimir-pdf` con el dominio real, Cloudflare
      y Umami (1.3); la CI ya lo mide contra `next start` en cada cambio (D-145).
- [ ] Prueba de carga k6 con los pasos de `OPERATIONS.md` (límites por IP subidos, `light_tasks_day` del plan `anon`
      a 1000 en la tabla `plans` y claves de prueba de Turnstile solo durante la prueba, `tests/load/recursos.sh` en el
      servidor) y resultados y concurrencias anotados en `OPERATIONS.md` (D-146, D-148 y D-149). Volver a dejar
      `RATE_LIMIT_PER_MINUTE`, `ANON_TOKENS_PER_IP_DAY`, `light_tasks_day` del plan `anon` (20) y las claves de
      Turnstile de producción al terminar (la cuota, con el valor anotado antes de subirla si se cambió desde la base).
- [x] Primera ejecución de G0-B en la CI: Lighthouse en el job `web`, regresión visual de la plantilla con el Chromium de
      Playwright y de los PDF en el job `python`; si una captura falla solo por el suavizado del texto, regenerar las
      referencias en la CI con `--update-snapshots` y revisarlas antes de confirmarlas (D-144).
      Hecho el 2026-11-26 (D-269): Lighthouse pasa en el job `web` y la regresión visual no se omite y pasa en `python` (sin regenerar referencias).
- [ ] escaner-pdf en un Android con Chrome y en un iPhone con Safari: permiso de cámara, borde detectado en vivo,
      varias páginas, filtro Documento con sombras reales, PDF descargado, instalación como aplicación y uso sin conexión
      tras la primera visita; con OCR al terminar, el PDF con texto.
- [ ] crear-collage en un Android con Chrome y en un iPhone con Safari: fotos desde la galería y con la cámara (permiso,
      cambio de cámara), encuadrar arrastrando con el dedo, intercambiar celdas, textos y stickers con los tiradores, y
      el PDF, el JPG y la impresión; en escritorio, un collage de 30 fotos grandes en varias páginas (memoria y tiempo).
- [ ] crear-collage a tamaño real: imprimir al 100 % la hoja de carné (35 × 45 y 26 × 32 mm) y el ID-1 por las dos caras
      en las impresoras de prueba y medirlos con regla; recortar por las marcas de corte. Confirmar antes de anunciarlo
      que las medidas oficiales siguen vigentes (D-107).
- [ ] Transcripción en el VPS: construir worker-av (baja el modelo small, 483 MB; medium solo si se quiere la precisión
      alta, con `--build-arg WHISPER_MODELS="small medium"`), transcribir una entrevista de 10 minutos en español y otra
      en inglés, medir el tiempo (en la máquina de trabajo, 0,72 veces la duración con 2 hilos; ajustar `time_limit` si el
      VPS es más lento) y que el propietario revise la calidad en español antes de anunciarla.
- [ ] copiar-de-pdf con la pila completa en Chrome, Firefox y Safari: reconocer bloques de un informe, copiar una tabla y
      pegarla en Excel y en Word, copiar una imagen, y un escaneo que pasa por el OCR antes del análisis.
- [ ] Lote D2 de F2 con la pila completa: un PDF con tablas a Excel, ODS, CSV y JSON; un informe a PowerPoint en los tres
      modos; un escaneo a Word con OCR; un PDF largo a EPUB fluido y fijo; y convertir-desde-pdf con varios formatos.
      `workerconvert` sin reinicios por memoria (Docling y LibreOffice en el mismo contenedor de 5 GB).
- [ ] Lote D1 de F2 con la pila completa: pdf-a-pdfa de un PDF con fuentes sin incrustar (informe y aviso; con
      «rasterizar», PDF/A-2b que veraPDF acepta), validar-pdfa de un PDF/A real, pdf-a-tiff G4 de 200 páginas y
      pdf-a-txt de un escaneo (cuenta una tarea de OCR); `workerocr` sin reinicios por memoria con veraPDF.
- [ ] Lote C de F5 con la pila completa: raw-a-jpg de un CR2, un NEF y un ARW reales (LibRaw), psd-a-png de un PSD de
      Photoshop con capas y efectos, png-a-svg de un logotipo y quitar-fondo de una foto de producto y de un retrato con
      «Refinar los bordes»; `workermedia` (1,5 GB) sin reinicios por memoria y sin intentos de descarga del modelo.
- [x] G1-A con la pila completa: la imagen `worker-pdf` construye con el perfil FOGRA39 de `infra/icc` (D-154) y
  pdf-a-jpg en CMYK lo incrusta; `egressweb` y `egressai` arrancan con `conversor-smokescreen` (D-155); en la web en
  inglés, las notas de reparar-pdf, comprimir-pdf y proteger-pdf salen en inglés (D-151).
  Hecho el 2026-11-26 (D-269): `images.yml` construye `worker-pdf` (el SHA-256 de FOGRA39 coincide y `CMYK_ICC_PROFILE`
  apunta a él); dentro de la imagen pasan `test_jpg_cmyk_embeds_the_profile` y `tests/test_notas_idioma.py` (11 de 11), y
  `egressweb` y `egressai` arrancan sanos en el Compose local con la imagen de `infra/smokescreen/Dockerfile` (D-267).
- [ ] Lote C de F2 con la pila completa: un EPUB a PDF (índice al principio), un CBR en RAR, un DjVu, un EML con
      adjuntos, un MSG de Outlook real, un DXF de un programa de CAD y un .pages; `workermedia` y `workerofficeheavy`
      sin reinicios por memoria (`docker stats`).
- [ ] Lote J de F6: pst-a-mbox y pst-a-pdf con un PST real de Outlook (readpst en workermedia); si salen bien, quitar `default_enabled=False` y su motivo en `config/tools-notes.yaml`.
- [ ] Lote K de F6: Landlock disponible dentro de `workerutils` en el Docker del VPS (perfil seccomp por defecto de Docker 23 o posterior); si no, latex-a-pdf falla con `ENGINE_FAILED sandbox` y hay que actualizar Docker. Comprobar latex-a-pdf y drawio-a-pdf y drawio-a-png con Gotenberg real.
- [ ] Lote M de F6: captura-web contra páginas reales con `gotenbergweb` y `egressweb` (y bloqueada contra 169.254.169.254, localhost y una IP privada tras redirección, 16.4); udf-a-pdf con documentos UDF reales de UYAP antes de encenderla (`TOOL_UDF_A_PDF_ENABLED=true` y quitar `default_enabled=False`).
- [ ] Landlock en el VPS (D-227, D-230): que el perfil de seccomp de Docker deje pasar `landlock_create_ruleset`, `landlock_add_rule` y `landlock_restrict_self` en `workerutils` (latex-a-pdf) y `workermedia` (pst-a-mbox y pst-a-pdf); sin ellas esas herramientas fallan cerradas con ENGINE_FAILED «sandbox». Comprobar con un latex-a-pdf de prueba tras desplegar.
- [ ] `gotenbergweb` con `--chromium-deny-list` (D-233) y `--chromium-allow-list` (D-275; en local ya salen example.com y Wikipedia): comprobar en el VPS que web-a-pdf y captura-web siguen funcionando con páginas reales y que una página que enmarca `http://127.0.0.1:3000/health` sale con el marco vacío.
- [ ] Gotenberg principal con `--chromium-deny-list=^file:(?!///tmp/[^/]+/[^/]).*` (D-246): escribir-pdf, html-a-pdf y
      drawio-a-pdf siguen funcionando con Gotenberg real y un HTML que pide `file:///etc/passwd` sale sin ese contenido.

## Cierre operativo de F7 (3D, D-259)

- [ ] F7 necesita el perfil de 16 vCPU y 64 GB (`gen_coolify_compose.py --profile 16`): `workermesh` y `workercad` con 4 GB
      cada uno y `MESH_MEMORY_MB=2600` (dos hijos a la vez caben en 6 GB).
- [ ] Construir `worker-mesh` y `worker-cad` en `images.yml` (LibreDWG 0.14 compilado con su SHA-256, OpenSCAD de Debian;
      hecho el 2026-11-26, D-269) y comprobar en el VPS: scad-a-stl real, un `import("/etc/hostname")` que no lee nada fuera del trabajo, dwg-a-dxf y
      dwg-a-pdf con DWG reales de AutoCAD 2000 a 2018.
- [ ] Landlock en `workermesh` y `workercad` (el proceso hijo de las mallas y OpenSCAD/LibreDWG fallan cerrados sin él).
- [x] CI: la prueba de bgcode real (16.5) clona los datos de prueba de libbgcode; comprobar que pasa y, si Prusa cambia el
      repositorio, apuntar `BGCODE_SAMPLES` a otra carpeta de muestras de PrusaSlicer 2.6 o posterior.
      Hecho el 2026-11-26 (D-269): el clon de libbgcode funciona y la prueba no se omite y pasa.
- [ ] Un gcode-a-bgcode real abierto en una Prusa MK4 o CORE One (miniatura, tiempo y filamento en la pantalla) y un
      .gcode.3mf real de Bambu Studio en extraer-gcode-3mf.
- [ ] Visores en móviles reales (Safari de iOS y Chrome de Android): visor-3d con un STL de 50 MB y visor-gcode con un
      G-code de 100 MB sin que la pestaña se cierre por memoria.

