"use client";

// crear-collage: fotos del editor. El navegador las decodifica con la orientación EXIF ya aplicada; para dibujar se
// guarda una copia reducida (el archivo original es el que va al worker para exportar).
import { uniqueName } from "@conversor/client-tools/collage/editor";
import { exifDate, extractExif } from "@conversor/client-tools/exif";
import { megapixels } from "@conversor/client-tools/rasters";
import { imageSize } from "@conversor/client-tools/sniff";
import { ToolError } from "@conversor/client-tools/tool-error";

import { errorText, toolErrorParts, type ErrorTranslator } from "./error-text";

/** Lado mayor de la copia con la que se dibuja el editor (el zoom de la celda no necesita más). */
const PREVIEW_SIDE = 1400;
const THUMB_SIDE = 160;

/**
 * Píxeles que se admiten al añadir una foto: los mismos con los que el worker la decodifica al exportar
 * (`DECODE_MAX_PIXELS` de client-tools/inputs.ts, que no se importa aquí para no traer pdf-lib a la página). Una de
 * 20 000 × 20 000 (400 MP, 1,6 GB de RGBA) se decodificaba entera en la página y podía tumbar la pestaña en un móvil.
 *
 * Se rechaza en lugar de reducirla al decodificar (`createImageBitmap` con `resizeWidth`): el navegador la decodifica
 * entera antes de escalarla, así que el pico de memoria sería el mismo, y el worker exporta con el archivo original (los
 * bytes tal cual en el PDF, o decodificado con el mismo límite), que fallaría después. 100 MP sobran para imprimir: un
 * A3 a 300 ppp son 17 MP.
 */
export const PHOTO_MAX_PIXELS = 100_000_000;
/** Lo que se lee para saber el tamaño: en un JPEG, el marco va tras el EXIF y los perfiles de color. */
const HEAD_BYTES = 4 * 1024 * 1024;

export interface EditorPhoto {
  /** Nombre único con el que va al worker. */
  id: string;
  file: File;
  /** Tamaño original ya orientado. */
  width: number;
  height: number;
  bitmap: ImageBitmap;
  /** URL de una miniatura JPEG para la lista. */
  thumb: string;
  /** Fecha de captura del EXIF («AAAA-MM-DDTHH:MM:SS», hora de la cámara) o null. */
  taken: string | null;
}

/** Fecha de captura del EXIF: en un JPEG está al principio; del resto se lee el archivo si no es enorme. */
async function readTaken(file: File): Promise<string | null> {
  const jpeg = file.type === "image/jpeg" || /\.jpe?g$/i.test(file.name);
  if (!jpeg && file.size > 32 * 1024 * 1024) return null;
  try {
    const bytes = new Uint8Array(await (jpeg ? file.slice(0, 256 * 1024) : file).arrayBuffer());
    return exifDate(extractExif(bytes));
  } catch {
    return null;
  }
}

/** La fecha de captura para el pie: «12/03/2026 10:45» en español y «2026-03-12 10:45» en inglés (sin ambigüedad). */
export function formatTaken(taken: string, locale: "es" | "en"): string {
  const [date, time] = taken.split("T");
  const [y, m, d] = date.split("-");
  const hm = time.slice(0, 5);
  return locale === "es" ? `${d}/${m}/${y} ${hm}` : `${y}-${m}-${d} ${hm}`;
}

async function thumbnail(bitmap: ImageBitmap): Promise<string> {
  const scale = Math.min(1, THUMB_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d")?.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.8));
  return URL.createObjectURL(blob ?? new Blob());
}

/** Una foto que declara más píxeles de los admitidos no se decodifica: `image_pixels:400>100`, como en el worker. */
export async function checkPhotoPixels(file: Blob): Promise<void> {
  const size = imageSize(new Uint8Array(await file.slice(0, HEAD_BYTES).arrayBuffer()));
  if (size && size.width * size.height > PHOTO_MAX_PIXELS)
    throw new ToolError("LIMIT_EXCEEDED", `image_pixels:${megapixels(size.width, size.height, PHOTO_MAX_PIXELS)}`);
}

/** Lo que se dice de una foto que no se ha podido añadir: el motivo si es su tamaño y, si no, `unreadable`. */
export function photoProblem(err: unknown, name: string, unreadable: string, te: ErrorTranslator): string {
  const { code, detail } = toolErrorParts(err, "");
  return code === "LIMIT_EXCEEDED" ? `${name}: ${errorText(te, code, detail)}` : unreadable;
}

/** Decodifica la foto (lanza si el navegador no puede leerla o si tiene demasiados píxeles). */
export async function loadPhoto(file: File, usedNames: Set<string>): Promise<EditorPhoto> {
  await checkPhotoPixels(file);
  const full = await createImageBitmap(file, { imageOrientation: "from-image" });
  const { width, height } = full;
  const scale = Math.min(1, PREVIEW_SIDE / Math.max(width, height));
  let bitmap = full;
  if (scale < 1) {
    bitmap = await createImageBitmap(full, {
      resizeWidth: Math.max(1, Math.round(width * scale)),
      resizeHeight: Math.max(1, Math.round(height * scale)),
      resizeQuality: "high",
    });
    full.close();
  }
  const id = uniqueName(file.name, usedNames);
  return { id, file, width, height, bitmap, thumb: await thumbnail(bitmap), taken: await readTaken(file) };
}

export function releasePhoto(photo: EditorPhoto): void {
  photo.bitmap.close();
  URL.revokeObjectURL(photo.thumb);
}

/** La foto con el nombre que espera el documento. */
export function photoFile(photo: EditorPhoto): File {
  return new File([photo.file], photo.id, { type: photo.file.type });
}
