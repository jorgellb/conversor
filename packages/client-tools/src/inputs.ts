// Comprobaciones de los archivos antes de abrirlos (D-336): un archivo vacío, uno cuyo contenido no es lo que dice su
// extensión (un PNG llamado .pdf) y una imagen con más píxeles de los que caben en la memoria de una pestaña. Sin ellas,
// el error llegaba tarde y sin motivo («Algo ha fallado», «archivo dañado» con la salida a reparar-pdf para una foto) o
// la pestaña se quedaba sin memoria al decodificar.
import { ToolError, extOf, type InFile } from "./common";
import type { ImageCodec } from "./imagetools";
import { megapixels } from "./rasters";
import { imageSize, sniffImage } from "./sniff";

/** Imágenes de mapa de bits que decodifica el navegador (o jSquash, UTIF). */
const RASTER = new Set(["jpg", "png", "webp", "gif", "bmp", "tiff", "avif", "ico"]);

/**
 * Máximo de píxeles que se piden al navegador al decodificar una imagen en cualquier herramienta (≈ 400 MB de RGBA). Las
 * que trabajan con los píxeles (convertir, comprimir…) tienen además el de 50 MP de `rasters.ts`. Con 20 000 × 20 000,
 * png-a-jpg y comprimir-imagen acababan en «Algo ha fallado» (el lienzo de salida no cabe) e imagenes-a-pdf tardaba 45 s.
 */
export const DECODE_MAX_PIXELS = 100_000_000;
/**
 * redimensionar-imagen sí puede con más: decodifica y dibuja en un lienzo más pequeño (20 000 × 20 000 a la mitad, en
 * unos 10 s en un ordenador). Es la herramienta a la que se manda a quien tiene una imagen demasiado grande.
 */
export const RESIZE_MAX_PIXELS = 400_000_000;

function startsWith(b: Uint8Array, text: string, at = 0): boolean {
  for (let i = 0; i < text.length; i += 1) if (b[at + i] !== text.charCodeAt(i)) return false;
  return true;
}

function isPdf(b: Uint8Array): boolean {
  // Como los lectores: «%PDF-» en los primeros 1024 bytes (puede haber basura delante).
  const end = Math.min(b.length, 1024) - 5;
  for (let i = 0; i <= end; i += 1) if (b[i] === 0x25 && startsWith(b, "%PDF-", i)) return true;
  return false;
}

/** Tipo real, solo cuando se sabe con seguridad y sirve para explicar el error: «PNG», «PDF», «ZIP»… */
function realType(b: Uint8Array): string | null {
  if (isPdf(b)) return "PDF";
  const image = sniffImage(b);
  if (image) return image.toUpperCase();
  if (startsWith(b, "PK\x03\x04")) return "ZIP";
  return null;
}

/**
 * Archivo vacío (`file_empty:nombre`) o con otro contenido que el de su extensión (`wrong_type:PNG>nombre`). Un PNG
 * llamado .jpg no es un error (el navegador lo decodifica por su contenido); un PNG llamado .pdf, sí, salvo en las
 * herramientas que deciden por el contenido (`byContent`: leer-codigo-qr lee igual una foto llamada .pdf).
 */
export function checkInputs(files: InFile[], byContent = false): void {
  for (const file of files) {
    if (!file.bytes.length) throw new ToolError("CORRUPT_FILE", `file_empty:${file.name}`);
    if (byContent) continue;
    const ext = extOf(file.name);
    if (ext !== "pdf" && !RASTER.has(ext)) continue;
    const real = realType(file.bytes);
    if (!real) continue;
    const fits = ext === "pdf" ? real === "PDF" : real !== "PDF" && real !== "ZIP";
    if (!fits) throw new ToolError("UNSUPPORTED_FORMAT", `wrong_type:${real}>${file.name}`);
  }
}

/** Una imagen que declara más de `max` píxeles no se decodifica: `image_pixels:400>100`. */
export function checkImagePixels(file: InFile, max = DECODE_MAX_PIXELS): void {
  const size = imageSize(file.bytes);
  if (size && size.width * size.height > max)
    throw new ToolError("LIMIT_EXCEEDED", `image_pixels:${megapixels(size.width, size.height, max)}`);
}

/** El códec del navegador, que antes de decodificar mira el tamaño que declara la imagen. */
export function guardCodec(codec: ImageCodec, max = DECODE_MAX_PIXELS): ImageCodec {
  return {
    ...codec,
    async decode(file, options) {
      checkImagePixels(file, max);
      return codec.decode(file, options);
    },
  };
}
