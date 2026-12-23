# Despliegue en Coolify (13)

## 1. Requisitos y preparación del VPS

Ubuntu Server LTS, 8 vCPU dedicadas, 32 GB de RAM y 400 GB de NVMe para F1 a F4 (3.1); con el vídeo de F5 y el 3D de F7,
16 vCPU y 64 GB, con las variables de `python scripts/gen_coolify_compose.py --profile 16` (`workermesh` y `workercad`
con 4 GB cada uno, D-259). Usuario con clave SSH, sin
acceso por contraseña, `unattended-upgrades`, swap de 8 GB con `vm.swappiness=10`. Si hay disco de bloques, móntalo en
`/srv/conversor` (ver «Volúmenes»).

Cortafuegos del proveedor: 22 desde las IP de administración y 80/443 solo desde los rangos de Cloudflare. Si el
proveedor no tiene cortafuegos, usa la cadena `DOCKER-USER` (Docker se salta UFW). El cron semanal que actualiza los
rangos está en `OPERATIONS.md`.

## 2. Coolify

Instala Coolify v4 con su script oficial y la versión estable fijada. Pon el panel detrás de su dominio y de Cloudflare
Access y cierra después 8000, 6001 y 6002. Opcional: gVisor (`runsc`) y `WORKER_RUNTIME=runsc`.

## 3. Registro de imágenes

Las imágenes son privadas (GHCR). En el VPS: `docker login ghcr.io` con un token de solo lectura (`read:packages`).
Las publica `.github/workflows/images.yml` con etiquetas de versión (`v0.1.0` → `0.1.0`) y `sha-<commit>`. Sin GitHub
Actions (por ejemplo, si la cuenta no tiene minutos), se construyen y suben las mismas 14 imágenes desde cualquier máquina
con Docker y buildx: `docker login ghcr.io` con un token `write:packages` y
`GHCR_OWNER=<propietario> IMAGE_TAG=0.1.0 sh scripts/build_push_images.sh` (unos 60 GB de disco y una o dos horas). Con
`PUSH=0` las construye y las carga en el Docker local sin subirlas (para probarlo antes de tener el token).

## 4. Alta del recurso

Proyecto `{{PRODUCTO}}`, entorno `production`, recurso Docker Compose desde el repositorio, archivo
`docker-compose.coolify.yml`. Dominios: `web` → `{{DOMINIO}}`, `api` → `api.{{DOMINIO}}`, `upload` →
`upload.{{DOMINIO}}`, `files` → `files.{{DOMINIO}}` (variables `SERVICE_URL_*`).

## 5. Variables

Coolify genera `SERVICE_USER_POSTGRES`, `SERVICE_PASSWORD_POSTGRES`, `SERVICE_PASSWORD_VALKEY`,
`SERVICE_PASSWORD_64_AUTH`, `SERVICE_PASSWORD_64_FILES`, `SERVICE_PASSWORD_64_ANON`, `SERVICE_PASSWORD_64_JOBSECRETS` y
`SERVICE_PASSWORD_WORKERDB`. Debes darle: `GHCR_OWNER`, `IMAGE_TAG`, `APP_NAME`, `ADMIN_EMAILS`, `SMTP_URL`, `MAIL_FROM`,
`TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` y, para pagos (D-273), `PAYPAL_ENV` (`sandbox` o `live`),
`PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET`, `PAYPAL_WEBHOOK_ID` y los datos del emisor de las facturas
(`INVOICE_ISSUER_NAME`, `INVOICE_ISSUER_TAX_ID`, `INVOICE_ISSUER_ADDRESS`, `INVOICE_ISSUER_EMAIL`). Sin NIF del emisor
la API no cobra. El precio (`PASS_PRICE_CENTS=100`, IVA incluido) y la duración (`PASS_HOURS=24`) tienen valor por
defecto, como el resto (sección 14).

## 6. Cloudflare

DNS con proxy para el dominio y `api`, `upload` y `files`; SSL Full (strict) con certificado de origen; WAF sin bloquear
los avisos de PayPal (`/v1/billing/webhook`) ni a los servidores de Dropbox cuando se active; widget de Turnstile; caché
de HTML de herramientas sin cookie de sesión con purga en cada despliegue.

## 7. Primer despliegue y administrador

Orden automático: `prepare` → `migrateauth` → `migrate` → servicios. Regístrate en la web con `{{EMAIL_ADMIN}}`
(incluido en `ADMIN_EMAILS`, la API lo trata como administrador) y entra en `/es/admin`.

## 8. OpenRouter

Llega con F3.

## 9. Copias, restauración y actualización

Tarea programada de Coolify en `apiint` cada 6 horas con tiempo máximo 3.600 s: `python -m app.ops.backup`. Restaurar:
`python -m app.ops.restore /srv/backups/postgres/<archivo>.dump`. Actualizar: nueva etiqueta en `IMAGE_TAG`, despliegue
en horas valle (los workers paran en caliente hasta 10 minutos).

## 10. Disco lleno

La guarda rechaza subidas al 85 % de uso o con menos de `DISK_MIN_FREE_GB` libres y avisa por correo. Ver
`OPERATIONS.md`.

## 11. Pagos en producción

1. En developer.paypal.com, una aplicación REST (primero en *Sandbox*, luego en *Live*) con su cliente y su secreto.
2. Un webhook a `https://api.<dominio>/v1/billing/webhook` con los eventos `PAYMENT.CAPTURE.COMPLETED`,
   `PAYMENT.CAPTURE.DENIED`, `PAYMENT.CAPTURE.REFUNDED` y `PAYMENT.CAPTURE.REVERSED`; su id va en `PAYPAL_WEBHOOK_ID`.
   `PAYPAL_ENV` tiene que ser el modo de esa aplicación: un aviso cuyo certificado no está en `api.paypal.com` (`live`) o
   `api.sandbox.paypal.com` (`sandbox`) se rechaza con 400 sin preguntar a PayPal, y en el log de `api` sale «aviso de
   PayPal rechazado sin comprobar la firma» con la cabecera que falla. Haz una compra de prueba en cada modo y mira en el
   panel de PayPal (*Webhooks events*) que el aviso consta como entregado.
3. Datos del emisor (autónomo) en `INVOICE_ISSUER_*`. Las devoluciones se hacen desde el panel (Pagos), que devuelve el
   dinero en PayPal y emite la rectificativa; el libro de facturas expedidas se descarga en CSV desde el mismo panel.
4. Alta en OSS si se vende a consumidores de otros países de la UE y textos de términos y reembolsos revisados
   (`LEGAL.md`). VERI*FACTU: obligatorio para autónomos desde julio de 2027 (`DEPLOY-CHECKLIST.md`).

## Volúmenes

`filestore` y `backups` son volúmenes con nombre. Para usar el disco dedicado, cámbialos a *bind mounts* sobre
`/srv/conversor/files` y `/srv/conversor/backups` con propietario 10001. Crecer a un segundo servidor exigiría
almacenamiento compartido (NFS u otro): fuera de alcance (4.7).

## Límite del CDN

Las condiciones de Cloudflare no permiten servir vídeo ni una proporción desproporcionada de archivos grandes desde el
CDN. Si el volumen servido por `files` crece, el plan B es servir `files.` sin proxy de Cloudflare (DNS gris) con su
propio certificado y límite de ritmo en Caddy.
