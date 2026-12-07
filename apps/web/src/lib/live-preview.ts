// Vista previa en vivo de las opciones: herramientas del navegador que cambian cómo se ve la página (D-318) o la imagen y
// lo que pesa (D-319). Con cada cambio se vuelve a hacer la tarea en el navegador y se enseña lo que saldría.

export const LIVE_PREVIEW = new Set([
  "marca-de-agua-pdf",
  "numerar-paginas-pdf",
  "varias-paginas-por-hoja",
  "cambiar-tamano-pagina-pdf",
  "cortar-paginas-por-la-mitad",
]);

/** Por encima, rehacer la tarea con cada tecla ya no es inmediato (ni ligero en un móvil). */
export const LIVE_PREVIEW_MAX_MB = 10;

/** Imágenes: comparar el original con el resultado y ver lo que pesa con esa calidad, ese tamaño o ese formato (D-319). */
export const LIVE_IMAGE_PREVIEW = new Set([
  "comprimir-imagen",
  "redimensionar-imagen",
  "convertir-imagen",
  "png-a-jpg",
  "webp-a-jpg",
  "jpg-a-webp",
  "png-a-webp",
  "jpg-a-avif",
  "avif-a-jpg",
  "bmp-a-jpg",
  "tiff-a-jpg",
  "svg-a-png",
  "svg-a-jpg",
]);

/** Una foto de móvil pesa 3-8 MB; por encima, rehacerla con cada cambio ya no es inmediato. */
export const LIVE_IMAGE_MAX_MB = 15;
