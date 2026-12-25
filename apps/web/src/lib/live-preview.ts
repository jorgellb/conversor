// Vista previa en vivo de las opciones: herramientas del navegador que cambian cómo se ve la página (D-318) o la imagen y
// lo que pesa (D-319). Con cada cambio se vuelve a hacer la tarea en el navegador y se enseña lo que saldría.
import { extOf } from "./file-name";

export const LIVE_PREVIEW = new Set([
  "marca-de-agua-pdf",
  "numerar-paginas-pdf",
  "varias-paginas-por-hoja",
  "poster-en-varias-hojas",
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
  "marca-de-agua-imagen",
  "ajustar-imagen",
]);

/** Una foto de móvil pesa 3-8 MB; por encima, rehacerla con cada cambio ya no es inmediato. */
const LIVE_IMAGE_MAX_MB = 15;
/** Un GIF animado se rehace fotograma a fotograma: con 6 MB ya son varios segundos (D-433). */
const LIVE_GIF_MAX_MB = 3;
const ANIMATED = new Set(["comprimir-imagen", "redimensionar-imagen", "marca-de-agua-imagen", "ajustar-imagen"]);

export function liveImageMaxMb(slug: string, file: File | undefined): number {
  return file && ANIMATED.has(slug) && extOf(file.name) === "gif" ? LIVE_GIF_MAX_MB : LIVE_IMAGE_MAX_MB;
}

/** El primer PDF y lo que no es PDF (la imagen de la marca de agua): con varios PDF, la página es la del primero. */
export function liveInputs(files: File[], slug?: string): File[] {
  const pdf = files.find((f) => extOf(f.name) === "pdf");
  // El póster también se hace de una foto, y cada archivo es uno aparte: se enseña el primero.
  if (slug === "poster-en-varias-hojas") return files.slice(0, 1);
  return pdf ? [pdf, ...files.filter((f) => extOf(f.name) !== "pdf")] : [];
}

export function tooBigForLive(files: File[], maxMb: number): boolean {
  return files.reduce((sum, f) => sum + f.size, 0) > maxMb * 1024 * 1024;
}
