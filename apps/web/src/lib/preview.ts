// Qué resultados se pueden ver en la página antes de bajarlos (D-314), y compartir o copiar (D-315). Aparte de los
// componentes, que se cargan solo al terminar: ToolRunner decide con esto qué enseña sin cargarlos antes.

import { saveData } from "./save-data";

export type PreviewKind = "pdf" | "image" | "audio" | "video" | "text";

/** Formatos que cualquier navegador pinta en un `<img>` (TIFF y HEIC no). */
const IMAGE = new Set(["png", "jpg", "jpeg", "gif", "webp", "avif", "bmp", "ico", "svg"]);
/** Tipo con el que se pregunta al navegador si sabe reproducirlo. */
const MEDIA_TYPES: Record<string, string> = {
  mp3: "audio/mpeg",
  wav: "audio/wav",
  ogg: "audio/ogg",
  oga: "audio/ogg",
  opus: 'audio/ogg; codecs="opus"',
  m4a: "audio/mp4",
  aac: "audio/aac",
  flac: "audio/flac",
  weba: "audio/webm",
  mp4: "video/mp4",
  m4v: "video/mp4",
  webm: "video/webm",
  ogv: "video/ogg",
  mov: "video/quicktime",
};
const TEXT = new Set(["txt", "csv", "tsv", "md", "srt", "vtt", "json", "log"]);

/** Con varios archivos de salida, solo los primeros: los demás bajan en el ZIP o uno a uno. */
export const MAX_PREVIEWS = 4;

export function previewKind(name: string): PreviewKind | null {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  if (ext === "pdf") return "pdf";
  if (IMAGE.has(ext)) return "image";
  const media = MEDIA_TYPES[ext];
  if (media) return media.startsWith("audio/") ? "audio" : "video";
  if (TEXT.has(ext)) return "text";
  return null;
}

/** El PDF y la imagen bajan enteros: más que esto no se descarga solo para enseñarlo. */
const PREVIEW_MAX_BYTES = 20 * 1024 * 1024;

/** De un texto se lee solo el principio. */
export const TEXT_PREVIEW_BYTES = 8192;

/**
 * Qué recuadro lleva un resultado, o ninguno. Se decide con lo que se sabe al terminar la tarea (el nombre, el tamaño, de
 * dónde baja y si el navegador reproduce el formato), sin esperar a nada: el recuadro sale a la vez que «Descargar», con
 * su alto, y lo que llegue después no mueve la página. `locked`: el PDF sale con contraseña y no hace falta ni probar.
 */
export function previewPlan(
  file: { name: string; size: number; local: boolean },
  locked = false,
): PreviewKind | "locked" | null {
  const kind = previewKind(file.name);
  if (!kind || !file.size) return null;
  if (kind === "audio" || kind === "video") {
    const type = MEDIA_TYPES[file.name.split(".").pop()!.toLowerCase()];
    return document.createElement(kind).canPlayType(type) ? kind : null;
  }
  if (kind === "pdf" && locked) return "locked";
  // Del servidor no se pide nada que pese mucho, ni con «ahorro de datos».
  if (!file.local && saveData()) return null;
  return kind !== "text" && file.size > PREVIEW_MAX_BYTES ? null : kind;
}

/** Tipo de cada resultado al compartirlo o copiarlo: el servidor de descargas lo sirve como descarga, sin un tipo útil. */
const SHARE_TYPES: Record<string, string> = {
  pdf: "application/pdf",
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  avif: "image/avif",
  bmp: "image/bmp",
  svg: "image/svg+xml",
  ico: "image/x-icon",
  tif: "image/tiff",
  tiff: "image/tiff",
  txt: "text/plain",
  csv: "text/csv",
  tsv: "text/tab-separated-values",
  md: "text/markdown",
  srt: "text/plain",
  vtt: "text/vtt",
  json: "application/json",
  log: "text/plain",
  html: "text/html",
  xml: "application/xml",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  odt: "application/vnd.oasis.opendocument.text",
  ods: "application/vnd.oasis.opendocument.spreadsheet",
  odp: "application/vnd.oasis.opendocument.presentation",
  rtf: "application/rtf",
  epub: "application/epub+zip",
  zip: "application/zip",
};

export function fileType(name: string): string {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  return SHARE_TYPES[ext] ?? MEDIA_TYPES[ext]?.split(";")[0] ?? "application/octet-stream";
}

/** Lo que se comparte de una vez se descarga antes entero: más que esto, mejor bajarlo. */
export const SHARE_MAX_BYTES = 100 * 1024 * 1024;
export const SHARE_MAX_FILES = 10;
/** Un texto más largo no se pega con gusto en ningún sitio; una imagen más grande no cabe en el portapapeles de un móvil. */
const COPY_TEXT_MAX_BYTES = 1024 * 1024;
const COPY_IMAGE_MAX_BYTES = 20 * 1024 * 1024;
/**
 * Imágenes que el navegador decodifica para pasarlas a PNG, el único tipo de imagen que aceptan todos los portapapeles. Un
 * GIF no: se pegaría quieto (D-473).
 */
const COPY_IMAGE = new Set(["png", "jpg", "jpeg", "webp", "avif", "bmp"]);

/** Qué se copia de un resultado: el texto entero o la imagen. */
export function copyKind(name: string, size: number): "text" | "image" | null {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  if (TEXT.has(ext)) return size <= COPY_TEXT_MAX_BYTES ? "text" : null;
  if (COPY_IMAGE.has(ext)) return size <= COPY_IMAGE_MAX_BYTES ? "image" : null;
  return null;
}

/** Texto de un resultado: UTF-16 si lo dice su marca de orden de bytes y, si no, UTF-8 (sin la marca). */
export function decodeText(bytes: Uint8Array): string {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder("utf-16le").decode(bytes);
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder("utf-16be").decode(bytes);
  return new TextDecoder().decode(bytes);
}
