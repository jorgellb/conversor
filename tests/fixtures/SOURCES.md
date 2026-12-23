# Origen de las muestras de prueba

Todas las muestras se generan al ejecutar las pruebas, salvo una de terceros, de dominio público:

- `jfk.ogg`: 11 s del discurso inaugural de J. F. Kennedy (20 de enero de 1961), obra del Gobierno federal de EE. UU.
  (dominio público). Es la muestra de las pruebas de faster-whisper (`tests/data/jfk.flac` de
  https://github.com/SYSTRAN/faster-whisper), pasada a Opus mono de 24 kbps. Una voz no se puede generar sin un
  sintetizador (D-114).

- `scripts/fixtures/generate.py` (Pillow, pikepdf, img2pdf, FFmpeg y LibreOffice si está instalado): PDF con texto y con
  fotos, PDF escaneado, PDF cifrado, JPG, PNG, WEBP, TIFF multipágina, OGG, Opus, M4A, MP4, DOCX, un PDF falso y una
  lista HLS para las pruebas de seguridad.
- `packages/client-tools/test/images.fixture.ts`: imágenes mínimas (40 × 20 y 30 × 30 píxeles) generadas con Pillow.
- Las pruebas de TypeScript crean sus PDF con `@cantoo/pdf-lib`.
- Fuentes Noto (OFL-1.1) de https://github.com/notofonts, en `apps/web/public/fonts/` con su licencia.
- `escribir-indice.pdf`: generado con Chromium (Playwright, `page.pdf` con `outline` y `tagged`, la misma impresión que usa Gotenberg) a partir de un HTML propio con un índice que enlaza los títulos `h-uno` y `h-dos` y un campo `https://campo.invalid/texto/nombre` (F6-O1, D-234).
- `escribir-filas.pdf`: generado con Chromium (Playwright `page.pdf`) a partir de un HTML propio con tres secciones `fila-1`…`fila-3` enlazadas desde una lista oculta, para la combinación de correspondencia (F6-O2, D-236).
- `caja.dae`, `caja.3ds` y `caja.fbx`: una caja de 10 × 20 × 30 escrita con assimp por `_assimp_export` (`tests/test_mesh.py`), para probar esos formatos dentro de la imagen `worker-mesh`, que lleva solo los lectores (D-376).
- `movil.heic`: la foto de dos colores de `tests/test_imagenes_servidor.py` (función `heic`) codificada con `heif-enc`, para probar la conversión dentro de la imagen `worker-media`, que solo lleva el decodificador (D-376).
- `packages/client-tools/test/fixtures/firmado.pdf` y `cifrado-certificado.pdf`: dos páginas en blanco firmadas y una cifrada para un certificado, con pyHanko y la PKI de pruebas de `scripts/fixtures/pki.py` (D-370).
