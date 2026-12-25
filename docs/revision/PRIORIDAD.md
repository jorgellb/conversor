# Orden para revisar los textos de ayuda

Cada página de herramienta tiene su texto en `apps/web/content/es/<slug>.json` y `apps/web/content/en/<slug>.json`. Mientras
diga `"reviewed": false` lleva `noindex` y no está en el sitemap (8.2.5): no sale en Google.

El orden es una estimación por lo que suele buscarse en herramientas de este tipo; **no hay datos de búsqueda medidos**. Con
Search Console en marcha conviene rehacerlo con las impresiones reales.

## Cómo revisar una página

Unos 5 minutos por página: hay entre 265 y 620 palabras.

1. Abrir la página y leer la introducción y las preguntas.
2. Comprobar que lo que promete es lo que hace: formatos, límites, gratis o con pase.
3. Comprobar lo legal donde lo haya (firmas, facturas, contraseñas, IA, datos personales).
4. Si vale, cambiar `"reviewed": false` por `true` en español y, si también se ha leído, en inglés.

Cada idioma se indexa por su cuenta: se puede empezar solo por el español.

## Primera tanda: 20 páginas

unir-pdf, comprimir-pdf, pdf-a-word, word-a-pdf, pdf-a-jpg, jpg-a-pdf, editar-pdf, dividir-pdf, pdf-a-excel, firmar-pdf,
ocr-pdf, excel-a-pdf, ppt-a-pdf, desbloquear-pdf, proteger-pdf, girar-pdf, eliminar-paginas-pdf, convertir-imagen,
heic-a-jpg, generar-codigo-qr.

Con más cuidado: **firmar-pdf** (validez de la firma), **desbloquear-pdf** (solo quita lo que la persona puede abrir) y
**pdf-a-word** y **pdf-a-excel** (necesitan el pase).

## Segunda tanda: 45 páginas

comprimir-imagen, quitar-fondo, mp4-a-mp3, webp-a-jpg, png-a-jpg, jpg-a-png, pdf-a-png, imagen-a-texto, imagenes-a-pdf,
png-a-pdf, rellenar-pdf, marca-de-agua-pdf, numerar-paginas-pdf, organizar-pdf, extraer-paginas-pdf, pdf-a-ppt, epub-a-pdf,
leer-codigo-qr, redimensionar-imagen, recortar-imagen, censurar-imagen,
girar-imagen, marca-de-agua-imagen, ajustar-imagen, dividir-imagen, comprimir-office, desbloquear-office, proteger-office, unir-word, unir-excel, unir-powerpoint, unir-csv, dividir-excel, dividir-word, dividir-powerpoint, dividir-csv, crear-zip, crear-gif, doc-a-docx, xls-a-xlsx, ppt-a-pptx, comprimir-audio, convertir-audio, poster-en-varias-hojas, pdf-a-txt.

## Tercera tanda: 10 páginas

Piden una lectura más lenta porque hablan de IA, de vídeo o de obligaciones fiscales: transcribir-audio, traducir-pdf,
resumir-pdf, chat-pdf, comprimir-video, mov-a-mp4, html-a-pdf, facturae-a-pdf, validar-factura-electronica,
crear-factura-electronica (apagada por defecto: solo si se enciende).

## El resto

Por apartados del menú, empezando por Audio y Vídeo y por los conversores de imagen. Los de 3D, CAD y G-code tienen menos
búsquedas pero también menos competencia.
