// png-a-jpg, webp-a-jpg, comprimir-imagen y redimensionar-imagen (A.10). El lienzo del navegador decodifica y dibuja;
// JPEG, PNG y WebP se codifican en WebAssembly (MozJPEG, oxipng y libwebp de jSquash) con `wasmEncoding` (D-150).
import {
  MIME,
  ToolError,
  derivedName,
  extOf,
  withBatchZip,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { cleanGif, readGif, rewriteGif } from "./gif";
import { extractExif, insertExif, resetOrientation, stripJpegMetadata } from "./exif";

import { removeMetadata } from "./metadata";
import { MAX_PIXELS, checkWebpSide, flatten, type Rgba } from "./rasters";
import { imageSize, isAnimated, sniffImage } from "./sniff";
import type { Turn } from "./turn";
import { encodeJpeg, encodePng, encodeWebp, type WasmLoader } from "./wasmcodecs";

export type ImageFormat = "jpg" | "png" | "webp";

export interface Decoded {
  width: number;
  height: number;
  /** Objeto propio del códec (ImageBitmap en el navegador). */
  source: unknown;
}

/** Cómo entra la imagen en un lienzo de otra proporción: estirada, entera con márgenes o recortada al centro. */
export type Fit = "fill" | "contain" | "cover";

export interface DrawTarget {
  width: number;
  height: number;
  /** Color del lienzo bajo la imagen (sin él, transparente). */
  background?: string;
  fit?: Fit;
  /** Margen en píxeles a cada lado, dentro del lienzo (iconos de Apple y «maskable»). */
  inset?: number;
  /** Trozo de la imagen que se dibuja, en píxeles de ella; con él, `fit` e `inset` no cuentan (recortar-imagen). */
  crop?: { x: number; y: number; width: number; height: number };
  /** Girada o volteada; el tamaño del lienzo es ya el de la imagen girada, y lo demás no cuenta (girar-imagen). */
  turn?: Turn;
  /** Píxeles que sustituyen a los de debajo, ya con la imagen dibujada (censurar-imagen). */
  patches?: { x: number; y: number; pixels: Rgba }[];
  /** Marca de agua ya pintada, encima de todo: su medida en el lienzo, los centros donde va y cuánto se gira, en grados. */
  mark?: {
    pixels: Rgba;
    width: number;
    height: number;
    at: { x: number; y: number }[];
    angle: number;
    opacity: number;
  };
}

export interface ImageCodec {
  /** Decodifica aplicando la orientación EXIF. */
  /** `raw`: sin aplicar perfiles ICC ni gamma ni la orientación EXIF (texturas de glTF, que el estándar pide leer tal cual). */
  decode(file: InFile, options?: { raw?: boolean }): Promise<Decoded>;
  encode(img: Decoded, target: DrawTarget & { format: ImageFormat; quality: number }): Promise<Uint8Array>;
  /** Píxeles RGBA al tamaño pedido, para los codificadores en WebAssembly o TypeScript (AVIF, WebP, GIF, BMP, TIFF, ICO). */
  rgba?(img: Decoded, target: DrawTarget): Promise<Rgba>;
  /** Envuelve píxeles decodificados fuera del navegador (TIFF, SVG, o AVIF y WebP en WebAssembly). */
  fromRgba?(pixels: Rgba): Promise<Decoded>;
  /**
   * Un SVG pintado por el navegador al tamaño justo, con las letras del equipo (D-411); `null` si no puede (dibujo que no abre,
   * lienzo demasiado grande, HTML dentro en Safari). `paintSvg` no existe fuera de la web: entonces lo pinta resvg.
   */
  paintSvg?(svg: string, width: number, height: number, background?: string): Promise<Decoded | null>;
  close?(img: Decoded): void;
}

/**
 * Envuelve un códec para que JPEG, PNG y WebP salgan de MozJPEG, oxipng y libwebp en lugar del codificador del lienzo:
 * archivos más pequeños con la misma calidad e iguales en todos los navegadores (D-04, D-79 y D-150). El lienzo solo
 * decodifica y dibuja (tamaño, ajuste, fondo y margen). Sin `rgba` en el códec, se deja como está.
 *
 * Por encima de `maxPixels` (el límite de 50 MP de `rasters.ts`), o si el codificador en WebAssembly se queda sin
 * memoria, la imagen se codifica con el códec envuelto (el lienzo del navegador), como antes de D-150 (D-157): copiar
 * los píxeles RGBA al montón de WebAssembly no cabe en la memoria de una pestaña con imágenes tan grandes.
 */
export function wasmEncoding(codec: ImageCodec, load: WasmLoader, maxPixels = MAX_PIXELS): ImageCodec {
  const pixels = codec.rgba?.bind(codec);
  if (!pixels) return codec;
  const inWasm = async (img: Decoded, target: DrawTarget & { format: ImageFormat; quality: number }) => {
    if (target.format === "jpg") {
      const background = target.background ?? "#FFFFFF";
      return encodeJpeg(load, flatten(await pixels(img, { ...target, background }), background), target.quality * 100);
    }
    // El destino completo (con formato y calidad) llega también a `rgba`: lo usan los registros de las pruebas.
    const px = await pixels(img, target);
    if (target.format === "png") return encodePng(load, px);
    return encodeWebp(load, px, {
      quality: Math.min(100, Math.max(1, Math.round(target.quality * 100))),
      lossless: false,
    });
  };
  return {
    ...codec,
    async encode(img, target) {
      if (target.format === "webp") checkWebpSide(target.width, target.height);
      if (target.width * target.height > maxPixels) return codec.encode(img, target);
      try {
        return await inWasm(img, target);
      } catch (err) {
        // Un ToolError con código propio es una respuesta válida (p. ej. datos no válidos); lo demás (ExitStatus de
        // Emscripten o RangeError al reservar memoria, o el codificador sin resultado) se reintenta con el lienzo.
        if (err instanceof ToolError && err.code !== "INTERNAL") throw err;
        return codec.encode(img, target);
      }
    },
  };
}

export interface ImagenAJpgOptions {
  calidad: number;
  fondo: string;
  conservar_metadatos: boolean;
}

export interface ComprimirImagenOptions {
  calidad: number;
  formato: "mismo" | "jpg" | "webp";
  ancho_maximo: number | null;
  quitar_metadatos: boolean;
}

export interface RedimensionarOptions {
  modo: "porcentaje" | "ancho" | "alto" | "caja";
  porcentaje: number;
  ancho: number;
  alto: number;
  formato: "mismo" | ImageFormat;
  calidad: number;
}

const MAX_SIDE = 20000;

export function targetSize(w: number, h: number, o: RedimensionarOptions): { width: number; height: number } {
  let width: number;
  let height: number;
  switch (o.modo) {
    case "porcentaje":
      width = (w * o.porcentaje) / 100;
      height = (h * o.porcentaje) / 100;
      break;
    case "ancho":
      width = o.ancho;
      height = (h * o.ancho) / w;
      break;
    case "alto":
      height = o.alto;
      width = (w * o.alto) / h;
      break;
    case "caja": {
      const scale = Math.min(1, o.ancho / w, o.alto / h);
      width = w * scale;
      height = h * scale;
      break;
    }
    default:
      throw new ToolError("INVALID_OPTIONS", "Modo no válido");
  }
  width = Math.max(1, Math.round(width));
  height = Math.max(1, Math.round(height));
  if (width > MAX_SIDE || height > MAX_SIDE) throw new ToolError("LIMIT_EXCEEDED", `resize_side:>${MAX_SIDE}`);
  return { width, height };
}

export function sourceFormat(file: InFile): ImageFormat {
  const ext = extOf(file.name);
  if (ext === "jpg" || ext === "png" || ext === "webp") return ext;
  const kind = sniffImage(file.bytes); // una foto guardada como .gif
  if (kind === "jpg" || kind === "png" || kind === "webp") return kind;
  throw new ToolError("UNSUPPORTED_FORMAT", file.name);
}

/** Un GIF con todos sus fotogramas (D-433). Se mira el contenido: muchos bajan de la web llamándose .jpg o .webp. */
const isGif = (file: InFile) => sniffImage(file.bytes) === "gif";

/** El original que se devuelve porque ya estaba optimizado: sin sus metadatos si se pidió, pero sin perder el giro del móvil. */
function untouched(file: InFile, format: ImageFormat, clean: boolean): Uint8Array | null {
  const kind = sniffImage(file.bytes);
  if (!clean || kind !== format) return clean ? null : file.bytes;
  try {
    return removeMetadata(file.bytes, kind, "todo", true).bytes;
  } catch {
    return null; // cortada o rara: sus datos no se pueden quitar con seguridad
  }
}

async function animatedGif(
  codec: ImageCodec,
  file: InFile,
  quality: number,
  size: (d: { width: number; height: number }) => { width: number; height: number },
  progress?: Progress,
): Promise<Converted> {
  const source = readGif(file.bytes);
  const target = size(source);
  const { fromRgba, rgba } = codec;
  const bytes = await rewriteGif(file.bytes, {
    quality,
    size: target,
    resize: async (frame, to) => {
      if (!fromRgba || !rgba) throw new ToolError("INTERNAL", "códec sin píxeles");
      const img = await fromRgba.call(codec, frame);
      try {
        return await rgba.call(codec, img, to);
      } finally {
        codec.close?.(img);
      }
    },
    progress,
  });
  return { bytes, ...target, scaled: target.width !== source.width || target.height !== source.height };
}

function keepExif(original: Uint8Array, encoded: Uint8Array, format: ImageFormat): Uint8Array {
  if (format !== "jpg") return encoded;
  const exif = extractExif(original);
  return exif ? insertExif(stripJpegMetadata(encoded), resetOrientation(exif)) : encoded;
}

interface Converted {
  bytes: Uint8Array;
  width: number;
  height: number;
  /** Si han cambiado las medidas. */
  scaled: boolean;
}

async function convertOne(
  codec: ImageCodec,
  file: InFile,
  size: (d: Decoded) => { width: number; height: number },
  format: ImageFormat,
  quality: number,
  background?: string,
): Promise<Converted> {
  const img = await codec.decode(file);
  try {
    const target = size(img);
    const bytes = await codec.encode(img, { ...target, format, quality, background });
    return { bytes, ...target, scaled: target.width !== img.width || target.height !== img.height };
  } finally {
    codec.close?.(img);
  }
}

export async function imagenAJpg(
  files: InFile[],
  o: ImagenAJpgOptions,
  codec: ImageCodec,
  progress?: Progress,
): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  for (const [i, file] of files.entries()) {
    const res = await convertOne(
      codec,
      file,
      (d) => ({ width: d.width, height: d.height }),
      "jpg",
      o.calidad / 100,
      o.fondo,
    );
    const bytes = o.conservar_metadatos ? keepExif(file.bytes, res.bytes, "jpg") : stripJpegMetadata(res.bytes);
    outputs.push({ name: derivedName(file.name, "", "jpg"), bytes, mime: MIME.jpg });
    progress?.((i + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "imagenes-jpg.zip"), notes: [] };
}

export const IMAGE_NOTES = {
  es: {
    notSmaller: (f: string) => `${f}: ya estaba optimizada; se devuelve sin cambios.`,
    firstFrame: (f: string) => `${f}: era una animación; el resultado es solo el primer fotograma.`,
    cropWhole: (f: string) => `${f}: ya tenía esa forma y sale entera.`,
    cropScaled: (f: string) =>
      `${f}: no mide lo mismo que la primera, así que se ha recortado la misma parte en proporción.`,
    hidden: (n: number) => (n === 1 ? "Se ha tapado 1 zona." : `Se han tapado ${n} zonas.`),
    hideSafer:
      "Para un documento de identidad, una tarjeta u otros datos escritos, lo más seguro es taparlos con un color.",
    gifMade: (n: number, size: { width: number; height: number }, seconds: string) =>
      `${n} imágenes a ${size.width} × ${size.height}\u00a0px; cada vuelta dura ${seconds}\u00a0s.`,
    animationKept: (f: string) =>
      `${f}: es una animación en WEBP o PNG, que no se puede comprimir sin perderla; se devuelve sin cambios.`,
  },
  en: {
    notSmaller: (f: string) => `${f}: it was already optimised; it is returned unchanged.`,
    firstFrame: (f: string) => `${f}: it was an animation; the result is only the first frame.`,
    cropWhole: (f: string) => `${f}: it already had that shape, so it is kept whole.`,
    cropScaled: (f: string) =>
      `${f}: it is not the same size as the first one, so the same part was cropped in proportion.`,
    hidden: (n: number) => (n === 1 ? "1 area has been covered." : `${n} areas have been covered.`),
    hideSafer:
      "For an identity document, a card or other written data, covering it with a colour is the safest option.",
    gifMade: (n: number, size: { width: number; height: number }, seconds: string) =>
      `${n} images at ${size.width} × ${size.height}\u00a0px; each loop lasts ${seconds}\u00a0s.`,
    animationKept: (f: string) =>
      `${f}: it is a WEBP or PNG animation, which cannot be compressed without losing it; it is returned unchanged.`,
  },
};

export async function comprimirImagen(
  files: InFile[],
  o: ComprimirImagenOptions,
  codec: ImageCodec,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  const t = IMAGE_NOTES[locale === "en" ? "en" : "es"];
  const size = (d: { width: number; height: number }) => {
    const max = o.ancho_maximo ?? 0;
    return max && d.width > max
      ? { width: max, height: Math.max(1, Math.round((d.height * max) / d.width)) }
      : { width: d.width, height: d.height };
  };
  for (const [i, file] of files.entries()) {
    if (o.formato === "mismo" && isGif(file)) {
      const within = (done: number) => progress?.((i + done) / files.length);
      const res = await animatedGif(codec, file, o.calidad, size, within);
      const kept = res.bytes.length >= file.bytes.length && !res.scaled;
      const bytes = kept ? (o.quitar_metadatos ? cleanGif(file.bytes) : file.bytes) : res.bytes;
      if (kept) notes.push(t.notSmaller(file.name));
      const note = kept ? "NOT_SMALLER" : undefined;
      outputs.push({ name: derivedName(file.name, "-comprimida", "gif"), bytes, mime: MIME.gif, note });
      progress?.((i + 1) / files.length);
      continue;
    }
    const src = isGif(file) ? null : sourceFormat(file);
    const format: ImageFormat = o.formato === "mismo" ? src! : o.formato;
    if (isAnimated(file.bytes)) {
      const width = imageSize(file.bytes)?.width ?? Infinity;
      const bytes = untouched(file, format, o.quitar_metadatos);
      if (bytes && format === src && (!o.ancho_maximo || width <= o.ancho_maximo)) {
        const name = derivedName(file.name, "-comprimida", format);
        outputs.push({ name, bytes, mime: MIME[format], note: "NOT_SMALLER" });
        notes.push(t.animationKept(file.name));
        progress?.((i + 1) / files.length);
        continue;
      }
      notes.push(t.firstFrame(file.name));
    }
    const res = await convertOne(codec, file, size, format, o.calidad / 100, format === "jpg" ? "#FFFFFF" : undefined);
    let bytes = o.quitar_metadatos
      ? format === "jpg"
        ? stripJpegMetadata(res.bytes)
        : res.bytes
      : keepExif(file.bytes, res.bytes, format);
    let note: string | undefined;
    const original =
      bytes.length >= file.bytes.length && format === src && !res.scaled
        ? untouched(file, format, o.quitar_metadatos)
        : null;
    if (original) {
      // Nunca se entrega un archivo mayor que el original (NOT_SMALLER).
      bytes = original;
      note = "NOT_SMALLER";
      notes.push(t.notSmaller(file.name));
    }
    outputs.push({ name: derivedName(file.name, "-comprimida", format), bytes, mime: MIME[format], note });
    progress?.((i + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "imagenes-comprimidas.zip"), notes };
}

export async function redimensionarImagen(
  files: InFile[],
  o: RedimensionarOptions,
  codec: ImageCodec,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  for (const [i, file] of files.entries()) {
    if (o.formato === "mismo" && isGif(file)) {
      const within = (done: number) => progress?.((i + done) / files.length);
      const res = await animatedGif(codec, file, o.calidad, (d) => targetSize(d.width, d.height, o), within);
      const name = derivedName(file.name, `-${res.width}x${res.height}`, "gif");
      outputs.push({ name, bytes: res.bytes, mime: MIME.gif });
      progress?.((i + 1) / files.length);
      continue;
    }
    const format: ImageFormat = o.formato === "mismo" ? sourceFormat(file) : o.formato;
    if (isAnimated(file.bytes)) notes.push(IMAGE_NOTES[locale === "en" ? "en" : "es"].firstFrame(file.name));
    const res = await convertOne(
      codec,
      file,
      (d) => targetSize(d.width, d.height, o),
      format,
      o.calidad / 100,
      format === "jpg" ? "#FFFFFF" : undefined,
    );
    outputs.push({
      name: derivedName(file.name, `-${res.width}x${res.height}`, format),
      bytes: res.bytes,
      mime: MIME[format],
    });
    progress?.((i + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "imagenes-redimensionadas.zip"), notes };
}
