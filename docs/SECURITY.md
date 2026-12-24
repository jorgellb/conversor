# Seguridad (12)

## Matriz de secretos (12.1)

Definida en `packages/core/core/envguard.py`. `/readyz` falla en producción si un contenedor ve una variable que no le
toca; un worker en esa situación no arranca (código 78). En producción, el `/readyz` público solo responde `{"ok": true}` o
`{"ok": false}`: qué variables sobran, el disco, las colas y Gotenberg los dice el de `apiint` (sin dominio, solo en la red
interna) y, si algo falla, el log del contenedor. El resultado se guarda 5 segundos, así que llamarlo sin parar no abre
conexiones.

| Contenedor | Secretos permitidos |
| --- | --- |
| `web` | `AUTH_SECRET`, `AUTH_DATABASE_URL`, `SMTP_URL`, `GOOGLE_CLIENT_SECRET` |
| `api` | `FILE_TOKEN_SECRET`, `ANON_TOKEN_SECRET`, `JOB_SECRETS_KEY`, `PAYPAL_CLIENT_SECRET`, `SMTP_URL`, `TURNSTILE_SECRET_KEY`, `DATABASE_URL` |
| `apiint` | `FILE_TOKEN_SECRET`, `ANON_TOKEN_SECRET`, `DATABASE_URL`, `SMTP_URL`, `BACKUP_RESTIC_PASSWORD` |
| `beat` | `DATABASE_URL`, `SMTP_URL` |
| `migrate` | `DATABASE_URL` (y `WORKER_DB_PASSWORD` para crear el rol de los workers) |
| `workerpdf`, `workeroffice` | `JOB_SECRETS_KEY` (y `DATABASE_URL_WORKER`, rol limitado) |
| `workerocr`, `workerconvert`, `workerav`, `workermedia` | solo `DATABASE_URL_WORKER` y `VALKEY_URL` |
| `workersign` (sello de la plataforma, F4) | `SIGN_PKCS11_PIN` y el volumen `softhsm` del token; ningún otro contenedor los ve (comprobado en `tests/test_compose.py`, D-188). El PDF del usuario se lee con pyHanko antes de abrir el token y con la sesión abierta solo se firma (D-189) |
| `workerutils` (facturas electrónicas, F4) | solo `DATABASE_URL_WORKER` y `VALKEY_URL`; KoSIT escucha en 127.0.0.1 dentro del contenedor y no hay salida a internet (D-191) |
| `workersignverify` (verificar-firmas-pdf, F4) | solo `DATABASE_URL_WORKER` y `VALKEY_URL`: ni `SIGN_PKCS11_PIN` ni el volumen del token del sello (D-185) |

## Workers

Usuario 10001, `read_only` con `/tmp` de 64 MB, `cap_drop: [ALL]`, `no-new-privileges`, `pids_limit`, `mem_limit` igual a
`memswap_limit`, `cpus`, `oom_score_adj` +500 y `runtime` configurable (`WORKER_RUNTIME=runsc` con gVisor). Cada motor
externo (LibreOffice, FFmpeg, ffprobe, Calibre, ddjvu, heif-dec, veraPDF, pdftocairo, tiffcp, espeak-ng) corre con `run_engine`: entorno vacío salvo `PATH`,
`HOME` y `TMPDIR` del trabajo, nuevo grupo de procesos, `RLIMIT_AS` (o `RLIMIT_DATA` para Calibre, que lleva Chromium,
y para la JVM de veraPDF; D-52 y D-63) y tiempo límite que mata al grupo. El proceso del worker se marca con `PR_SET_DUMPABLE=0`, así que un motor no
puede leer su entorno por `/proc`. FFmpeg lleva `-nostdin` y lista blanca de protocolos; las listas HLS se rechazan por
tipo real. Calibre usa una configuración y una caché dentro del directorio del trabajo.

La API no abre los archivos de los usuarios en su proceso. La única excepción es el recuento de caracteres de pdf-a-audio
antes de encolar (9.3). Se hace en un proceso aparte (`python -I tools/av/contar_texto.py`) con `run_engine`: entorno
vacío, 1 GB y 90 s. Antes, la API se marca con `PR_SET_DUMPABLE=0`, como los workers, para que ese proceso (del mismo
usuario) no pueda leer sus secretos por `/proc`. Si el recuento falla, se encola igual y el worker lo vuelve a comprobar
todo (D-169).

## Redes (12.2)

`internal` (sin salida) para todo lo demás; `edge` solo para `web`, `api`, `apiint`, `beat` y `egressweb`. `gotenberg`
solo en `internal` y con todos los filtros de salida activados. `webrender` (sin salida) une `workeroffice`,
`gotenbergweb` y `egressweb`: `gotenbergweb` y `egressweb` no están en `internal`, porque cualquier servicio de esa red
podría usarlos para salir a internet (D-34). `egressweb` (Smokescreen, compilado desde su etiqueta v0.1.0 en una imagen `scratch` sin
usuario root, D-155) niega las IP privadas, de enlace local, CGNAT y de Docker; la API solo admite URL `http` o `https` con puerto 80 o 443 hacia nombres públicos, y el worker vuelve a
comprobar cada redirección. Prueba de humo en el VPS: una conexión a internet desde cada worker y desde `gotenberg`
debe fallar, y desde `workeroffice` solo sale por `egressweb` (DEPLOY-CHECKLIST).

Verificación de firmas (F4, D-185): `workersignverify` está en `internal` y `webrender` y sale solo por `egressweb`, a la
lista de confianza de la UE (beat, cada `EUTL_REFRESH_HOURS`) y, si el usuario lo pide, a los OCSP y CRL que nombran los
certificados del documento (URL que pone quien firmó: por eso van por `egressweb`, que niega las IP privadas). Las listas
se guardan en el volumen `eutl` solo si su firma valida, desde el ancla del DOUE que trae pyHanko; una descarga a medias
nunca sustituye a la versión buena (puntero `actual.json` atómico), y cada lista tiene un tope de 25 MB. El XML lo lee
pyHanko con su manejador restringido de lxml (sin entidades externas). Los PDF se abren con pyHanko en modo estricto (rechaza
las tablas de referencias híbridas que muestran contenidos distintos); solo si hay errores de estructura, en modo tolerante
y con un aviso destacado en el informe. Cada firma mal formada se informa sin detener las demás, la revocación en línea
tiene límites de peticiones, tamaño y tiempo por documento (D-186) y el informe HTML escapa todo lo que viene del archivo.

Las mallas 3D y el G-code (D-249, D-256 y D-258) no se analizan en el proceso del worker: un proceso hijo
(`tools/mesh/child.py`, con `python -I` y las rutas del código en el JSON del trabajo) corre bajo Landlock (lectura de su
carpeta y del código, escritura solo en ella, sin enlaces simbólicos), con `RLIMIT_DATA` de `MESH_MEMORY_MB` y 540 s.
Sin memoria sale con el código 5 y el trabajo falla con LIMIT_EXCEEDED en vez de matar al worker (que la cola
reintentaría). El padre comprueba con `lstat` que cada salida es un archivo regular dentro de la carpeta de salida antes de
entregarla. OpenSCAD, LibreDWG, Calibre y assimp corren igual, como programas o hijos aparte con Landlock.

## Entradas

Tipo real por bytes (`core/filetype.py`), nombres saneados, `lstat` antes de registrar salidas, límites de píxeles
(`IMAGE_MAX_PIXELS`, `RENDER_MAX_PIXELS`), bombas ZIP en Office cortadas (`core/zipguard.py`), rutas `../` rechazadas en
descargas y ZIP, contraseñas nunca en base de datos, logs ni argumentos en claro de Celery. EPUB y FB2 con `file:`, rutas
absolutas, `..` fuera del libro o entidades XML se rechazan antes de Calibre (D-53); SVG y FB2 se leen con defusedxml;
el HTML de los correos se sanea con nh3 y lo imprime `gotenberg` sin red (D-51); los cómics pasan por los límites de
las bombas de compresión y no se extrae nada con `..` ni rutas absolutas. En el navegador, los SVG los pinta la página
como `<img>`, donde no ejecutan scripts ni descargan nada, y sin las imágenes que enlazan; de reserva, resvg (D-411), y cada imagen decodificada tiene un límite de 50 MP
(D-79). zxing-cpp se carga desde el propio origen, nunca desde su CDN, y leer-codigo-qr muestra los enlaces sin abrirlos
(D-92). En el servidor, LibRaw revela los RAW en un proceso aparte con límites de memoria y tiempo (D-97) y el modelo de
rembg viene en la imagen, fijado por SHA-256, sin descargas en ejecución (D-96). En 3D: recuento de triángulos antes de cargar (API y
worker), topes de piezas, instancias, visitas de escena (DEF/USE), tamaño de atributos y capas externas de USD rechazadas
(D-250 y D-256); bgcode con topes de metadatos, miniaturas y G-code descomprimido y CRC de cada bloque (D-258); ZIP de
OpenSCAD y .gcode.3mf por `check_zip` y copias con tope; las variables del personalizador de OpenSCAD solo como literales.
En el navegador, los glTF con datos incrustados se pasan a URL blob: sin fetch y nada sale a la red (D-260).

## Web y descargas

Los modelos locales (rembg, faster-whisper) van dentro de las imágenes con su SHA-256 y los workers no los descargan al ejecutar (`HF_HUB_OFFLINE=1`; no tienen salida a internet). `Permissions-Policy` sin cámara salvo en escaner-pdf, crear-collage, crear-tarjeta y firmar-pdf (`camera=(self)`, D-76 y D-105) y sin micrófono salvo en escribir-pdf (`microphone=(self)` para el dictado, D-236); a esas páginas se llega con una carga completa para que el navegador aplique su política (D-246), y el dictado y la voz avisan antes de usarse de que el navegador puede enviar el audio o el texto a su fabricante. CSP con nonce por petición, `frame-ancestors 'none'`, Turnstile solo en páginas que suben archivos, HSTS con
`includeSubDomains` (12.4). `files.` responde con
`Content-Security-Policy: default-src 'none'; sandbox`, `Content-Disposition: attachment`, `nosniff`,
`Cross-Origin-Resource-Policy: same-site` y CORS solo para la web.

## Borrar la cuenta (D-277)

Better Auth solo borra la cuenta con una sesión abierta hace menos de 24 h, y la API exige lo mismo para borrar los datos
(`DELETE /v1/me`, `current_fresh_user`): el JWT lleva en `auth_time` cuándo se entró (`apps/web/src/lib/auth-claims.ts`),
que no cambia al pedir otro JWT ni al alargarse la sesión. Con una más antigua, o con un JWT que no lo dice, responde 403
`REAUTH_REQUIRED` sin tocar nada y la web pide volver a entrar.

## Abuso

Límite por minuto por IP en la API y en `pre-create` (por IP y por usuario), tokens anónimos por IP y día, cuotas por
plan y por clase de coste, IPv6 agrupada por /64 y `CF-Connecting-IP` solo desde rangos de Cloudflare.

El aviso de PayPal (`POST /v1/billing/webhook`) no gasta ese límite: tiene el suyo, 120 por minuto y por IP
(`WEBHOOK_PER_MINUTE`), y PayPal repite lo que reciba un 429. Antes de preguntar a PayPal si la firma es buena (una
llamada de hasta 20 s) se descartan con 400, sin llamar ni abrir la base de datos, los avisos sin las cinco cabeceras, con
un algoritmo o una dirección del certificado que no pueden ser suyos (tiene que ser https en `paypal.com`) o con una
hora ilegible o de más de un día en el futuro. Por antiguo no se rechaza ninguno: PayPal repite un aviso fallido
durante 3 días y no documenta si conserva la hora del primer envío. Cada proceso comprueba como mucho 8 firmas a la
vez
(`VERIFY_SLOTS`); sin hueco responde 503 y PayPal lo repite.

## Riesgos aceptados y pendientes

- Sin Docker en el entorno de desarrollo de esta entrega: falta comprobar en el VPS que Coolify conserva `runtime`,
  `read_only`, `cap_drop`, límites y redes internas (12.2).
- `style-src 'unsafe-inline'` (D-09).

## Compartir y servicios de terceros (8.2.4)

- «Enviar por correo» solo para cuentas con el correo verificado; el plan gratuito solo a su propia dirección y Pro
  hasta 3 destinatarios; Turnstile y `MAIL_SHARE_DAILY_LIMIT` por usuario y día. El correo lleva un enlace a
  `files./s/<id>/<archivo>?t=<token>` que caduca a las 24 horas; en la base de datos solo se guarda el hash del token, y
  Caddy pregunta a `apiint` antes de servirlo. Nunca se adjunta el archivo.
- Google Drive, Dropbox y OneDrive (este, D-298): el navegador habla directamente con ellos (ámbito `drive.file` en
  Drive); ninguna credencial pasa por el servidor. Sus dominios solo entran en la CSP de las páginas de herramientas
  cuando su flag está activo y hay claves.
- Añadir un archivo desde un enlace (D-298, `POST /v1/import/url`): la web no puede leer un archivo de otro servidor, así
  que lo descarga la API y se lo pasa al navegador sin guardarlo. Para que no sea una pasarela abierta ni una puerta a
  la red interna: hace falta sesión (la anónima pide Turnstile, que por eso se permite en la CSP de todas las páginas de
  herramienta, aunque su script solo se carga al pedir la sesión); `IMPORT_URL_PER_HOUR` por sesión, además del límite
  por minuto de la API; solo http y https, puertos 80 y 443, sin credenciales y con un servidor público
  (`check_web_url`, en la dirección y en cada redirección, hasta cinco); la conexión sale siempre por `egressweb`, que
  vuelve a negar las IP privadas al conectar (comprobado con nombres públicos que resuelven a 127.0.0.1, 10.0.0.1 y
  169.254.169.254); el tamaño es el de un archivo del plan (el anunciado se rechaza antes de empezar y el no anunciado
  corta la descarga); no se reenvía nada de quien lo pide (ni cookies ni cabeceras) y la respuesta sale como
  `application/octet-stream` con `Content-Disposition: attachment` y `nosniff`, nunca como una página; en los logs solo
  queda el nombre del servidor, porque la dirección entera puede llevar la clave de quien la comparte.

## Solicitar firmas (F4-C2, D-202)

- Solo pide firmas una cuenta con el correo verificado: Turnstile al crear, 3 solicitudes al día y 3 firmantes con la
  cuenta gratuita (Pro: `SIGN_REQUEST_DAILY_LIMIT` y 10 firmantes), contadas en Valkey (borrar no devuelve el cupo), 5
  abiertas a la vez (Pro, 50) y el documento preparado de un solo uso. Una dirección recibe como mucho 10 invitaciones o
  recordatorios al día de cualquier cuenta; los recordatorios, uno por firmante y día y tres en total. Los sellos de la
  solicitud cuentan para `SEAL_ACCOUNT_DAILY_LIMIT` al crearla. Cada invitación lleva «Informar de abuso».
- El firmante entra con un token aleatorio de 32 bytes que viaja en el fragmento de la URL (#…, no llega al servidor web);
  la base de datos solo guarda su hash y un recordatorio emite otro (el anterior deja de valer). Para firmar hace falta
  un código de 6 cifras enviado a su correo: se guarda como HMAC con un secreto del servidor, caduca a los 15 minutos,
  admite 5 intentos (el fallo se cuenta aunque la respuesta sea un error) y como mucho 5 códigos por hora y 20 en total,
  con Turnstile. Rechazar también pide el código. El token va en la ruta de `/v1/sign/{token}` (9.1) y un filtro lo
  quita de los logs de acceso de uvicorn.
- Las fases `firmante` y `final` aplican el sello de la plataforma con el nombre del firmante y la auditoría: solo las
  crean la API y beat, como trabajos de la solicitud (propietario «request»). POST /v1/jobs solo admite `preparar`
  (`precheck`) y el worker vuelve a comprobar el propietario.
- `files./r/<id>/<archivo>`: el documento en curso solo con el token de un firmante de esa solicitud mientras sigue
  abierta; el firmado y el certificado, con enlaces HMAC (prefijo propio, distinto de `/d/`) que caducan con los archivos
  (30 días). Rechazar, cancelar o caducar borra el documento al momento.
- La imagen de la firma se decodifica, se limita (400 KB, 2000 × 1000) y se vuelve a codificar en PNG; el certificado de
  auditoría escapa todo lo que viene de usuarios y Chromium (Gotenberg) no sale a la red.
- Los firmantes ven los nombres de los demás, no sus correos; el certificado de auditoría (que reciben todos) sí lleva
  los correos y la huella de la IP de cada paso, como prueba de la firma.

## Redacción y enlaces de PDF en el navegador (G1-A)

- redactar-pdf, con los dos métodos, borra del archivo los objetos a los que ya no llega nada (el contenido sustituido
  seguiría dentro del PDF aunque no se viera) y comprueba el resultado antes de entregarlo; con «eliminar», además, que
  bajo cada área no se dibuja nada antes de pintar los recuadros (D-153).
- lector-pdf solo hace pulsables los enlaces `http`, `https` y `mailto`, en una pestaña nueva con
  `noopener noreferrer`; `javascript:`, `file:` y las acciones de lanzar programas se ignoran (D-152).

## Facturas electrónicas (F4-D)

El XML del usuario se lee sin DTD ni entidades (defusedxml y lxml sin red) antes de llegar a KoSIT: un DOCTYPE o una
entidad se rechazan y KoSIT no se llama (pruebas de XXE y de bomba de entidades en `tests/test_facturas.py`). Tope de
20 MB por XML y 100 facturas por tarea; los ZIP pasan por zipguard (zip-slip, bombas). Los XSD de Facturae son
archivos de la imagen y se cargan sin red. El CSV del resumen protege las celdas que empiezan por `=`, `+`, `-`, `@`.
Las entradas se borran al terminar la validación (A.2).

## HTML que imprime Chromium (D-246)

Todo HTML que se envía al Gotenberg principal pierde antes cualquier `<meta http-equiv="refresh">` (escrito con entidades, mayúsculas o sin comillas), porque la CSP no impide una navegación; escribir-pdf además quita del cuerpo `meta`, `base`, `link`, marcos, objetos y guiones aunque se llame a la API sin pasar por el navegador. El Gotenberg principal lleva `--chromium-deny-list=^file:(?!///tmp/[^/]+/[^/]).*`: Chromium solo abre los archivos de la carpeta de su petición, nunca el listado de `/tmp` ni de otra carpeta. Pendiente de comprobar con el Gotenberg real en la CI.
