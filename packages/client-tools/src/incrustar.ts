// Imágenes dentro de un PDF, para todas las herramientas del navegador (D-373). Frente a `embedJpg` y `embedPng` de pdf-lib:
// - el perfil de color pasa al PDF: sin él, una foto de iPhone (Display P3) o una captura de Mac salía apagada;
// - una foto de móvil entra derecha según su EXIF, sin recomprimirla;
// - el PNG entra con su propia compresión (pdf-lib lo guardaba sin filtros: una foto, el doble de grande);
// - del JPEG no pasan al PDF la ubicación, los datos de la cámara ni el vídeo de las fotos en movimiento.
import { PDFDocument, PDFImage, PDFName, PDFRef, PDFStream, PngEmbedder } from "@cantoo/pdf-lib";
import { inflateSync, zlibSync } from "fflate";

import { crc32 } from "./dpi";
import { exifOrientation, extractExif } from "./exif";
import { concat, jpegLayout, stripJpeg, type MetadataReport } from "./metadata";
import { sniffImage } from "./sniff";

const be32 = (b: Uint8Array, o: number) => ((b[o] << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3]) >>> 0;
const ascii = (b: Uint8Array, o: number, n: number) => String.fromCharCode(...b.subarray(o, o + n));

// ——— Perfil de color ———

const SPACES: Record<string, { n: number; device: string }> = {
  GRAY: { n: 1, device: "DeviceGray" },
  "RGB ": { n: 3, device: "DeviceRGB" },
  CMYK: { n: 4, device: "DeviceCMYK" },
};

/** Nombre del perfil (etiqueta «desc»; en los de la versión 4 va en UTF-16). */
function profileName(icc: Uint8Array): string {
  const count = Math.min(100, be32(icc, 128));
  for (let i = 0; i < count; i += 1) {
    const o = 132 + i * 12;
    if (o + 12 > icc.length) break;
    if (ascii(icc, o, 4) !== "desc") continue;
    const from = be32(icc, o + 4);
    return ascii(icc, from, Math.min(400, be32(icc, o + 8))).replaceAll("\0", "");
  }
  return "";
}

const profiles = new WeakMap<PDFDocument, { icc: Uint8Array; ref: PDFRef }[]>();

/** ¿Cambia los colores? No si es sRGB (lo que ya se da por hecho), no es válido o no encaja con los canales. */
export function usefulProfile(icc: Uint8Array | null, channels: number): icc is Uint8Array {
  if (!icc || icc.length < 132 || be32(icc, 0) > icc.length || ascii(icc, 36, 4) !== "acsp") return false;
  if (SPACES[ascii(icc, 16, 4)]?.n !== channels) return false;
  return ["mntr", "scnr", "prtr", "spac"].includes(ascii(icc, 12, 4)) && !/sRGB/i.test(profileName(icc));
}

/** El perfil como flujo del PDF, uno por documento, si hace falta. */
function profileRef(doc: PDFDocument, icc: Uint8Array | null, channels: number): PDFRef | null {
  if (!usefulProfile(icc, channels)) return null;
  const space = SPACES[ascii(icc, 16, 4)];
  const known = profiles.get(doc) ?? [];
  const same = known.find((p) => p.icc.length === icc.length && p.icc.every((v, i) => v === icc[i]));
  if (same) return same.ref;
  const ref = doc.context.register(doc.context.flateStream(icc, { N: channels, Alternate: space.device }));
  profiles.set(doc, [...known, { icc, ref }]);
  return ref;
}

/** El espacio de color de una imagen de 1, 3 o 4 canales: con su perfil si lo cambia o, si no, el del dispositivo. */
export function colourSpace(doc: PDFDocument, icc: Uint8Array | null, channels: number): string | (string | PDFRef)[] {
  const ref = profileRef(doc, icc, channels);
  return ref ? ["ICCBased", ref] : { 1: "DeviceGray", 3: "DeviceRGB", 4: "DeviceCMYK" }[channels]!;
}

/** Perfil de un JPEG: va en uno o varios bloques APP2 numerados. */
function jpegProfile(b: Uint8Array, segments: { marker: number; start: number; end: number }[]): Uint8Array | null {
  const parts: Uint8Array[] = [];
  for (const s of segments)
    if (s.marker === 0xe2 && s.end - s.start > 18 && ascii(b, s.start + 4, 12) === "ICC_PROFILE\0")
      parts[b[s.start + 16]] = b.subarray(s.start + 18, s.end);
  const found = parts.filter(Boolean);
  return found.length ? concat(found) : null;
}

// ——— JPEG ———

/** El JPEG sin recomprimir y tal como está guardado (sin girar), con su perfil de color. */
export async function embedJpeg(doc: PDFDocument, bytes: Uint8Array): Promise<PDFImage> {
  let clean = bytes;
  let icc: Uint8Array | null = null;
  try {
    icc = jpegProfile(bytes, jpegLayout(bytes).segments);
    clean = stripJpeg(bytes, false, {} as MetadataReport);
  } catch {
    // Cabeceras raras: pdf-lib decide si vale.
  }
  const image = await doc.embedJpg(clean);
  await image.embed();
  const { dict } = doc.context.lookup(image.ref, PDFStream);
  const channels = { "/DeviceGray": 1, "/DeviceRGB": 3, "/DeviceCMYK": 4 }[String(dict.get(PDFName.of("ColorSpace")))];
  const ref = profileRef(doc, icc, channels ?? 0);
  if (ref) dict.set(PDFName.of("ColorSpace"), doc.context.obj(["ICCBased", ref]));
  return image;
}

// ——— PNG ———

interface Png {
  width: number;
  height: number;
  depth: number;
  /** 0 gris, 2 RGB, 3 paleta, 4 gris con transparencia, 6 RGB con transparencia. */
  type: number;
  interlaced: boolean;
  palette: Uint8Array | null;
  transparency: Uint8Array | null;
  icc: Uint8Array | null;
  /** Filas filtradas, ya descomprimidas. */
  rows: Uint8Array;
}

const CHANNELS: Record<number, number> = { 0: 1, 2: 3, 3: 1, 4: 2, 6: 4 };

/** Lee un PNG entero y comprobado, o nada si está dañado o es raro (entonces lo intenta pdf-lib). */
function readPng(b: Uint8Array): Png | null {
  const chunks: Record<string, Uint8Array> = {};
  const idat: Uint8Array[] = [];
  for (let o = 8; o + 12 <= b.length;) {
    const len = be32(b, o);
    if (o + 12 + len > b.length || crc32(b.subarray(o + 4, o + 8 + len)) !== be32(b, o + 8 + len)) return null;
    const type = ascii(b, o + 4, 4);
    const data = b.subarray(o + 8, o + 8 + len);
    if (type === "IDAT") idat.push(data);
    else chunks[type] ??= data;
    if (type === "IEND") break;
    o += 12 + len;
  }
  const head = chunks.IHDR;
  if (!head || head.length < 13 || !chunks.IEND || !idat.length) return null;
  const [width, height, depth, type] = [be32(head, 0), be32(head, 4), head[8], head[9]];
  if (!width || !height || !CHANNELS[type] || (type === 3 && !chunks.PLTE)) return null;
  const interlaced = head[12] !== 0;
  try {
    let icc: Uint8Array | null = null;
    if (chunks.iCCP) icc = inflateSync(chunks.iCCP.subarray(chunks.iCCP.indexOf(0) + 4)); // nombre, 0, método y cabecera zlib
    const size = interlaced ? 0 : height * (1 + Math.ceil((width * CHANNELS[type] * depth) / 8));
    const rows = interlaced ? new Uint8Array() : inflateSync(concat(idat).subarray(2));
    if (rows.length < size) return null;
    const png = { width, height, depth, type, interlaced, icc, rows: rows.subarray(0, size) };
    return { ...png, palette: chunks.PLTE ?? null, transparency: chunks.tRNS ?? null };
  } catch {
    return null;
  }
}

/**
 * Algunos bytes de cada píxel, con la fila todavía filtrada. Los filtros de PNG comparan cada byte con el mismo byte del
 * píxel vecino, así que separar la transparencia o quedarse con el byte alto de 16 bits no obliga a deshacerlos.
 */
function pick(png: Png, stride: number, wanted: number[]): Uint8Array {
  const line = 1 + png.width * stride;
  const out = new Uint8Array(png.height * (1 + png.width * wanted.length));
  let to = 0;
  for (let y = 0; y < png.height; y += 1) {
    const from = y * line;
    out[to++] = png.rows[from];
    for (let p = from + 1; p < from + line; p += stride) for (const k of wanted) out[to++] = png.rows[p + k];
  }
  return out;
}

/** Deshace los filtros de unas filas de un byte por píxel (o menos). */
function unfilter(rows: Uint8Array, line: number, height: number): Uint8Array {
  const out = new Uint8Array(line * height);
  for (let y = 0; y < height; y += 1) {
    const filter = rows[y * (line + 1)];
    const from = y * (line + 1) + 1;
    const to = y * line;
    for (let x = 0; x < line; x += 1) {
      const left = x ? out[to + x - 1] : 0;
      const up = y ? out[to + x - line] : 0;
      const corner = x && y ? out[to + x - line - 1] : 0;
      let guess = 0;
      if (filter === 1) guess = left;
      else if (filter === 2) guess = up;
      else if (filter === 3) guess = (left + up) >> 1;
      else if (filter === 4) {
        const toLeft = Math.abs(up - corner);
        const toUp = Math.abs(left - corner);
        const toCorner = Math.abs(left + up - 2 * corner);
        guess = toLeft <= toUp && toLeft <= toCorner ? left : toUp <= toCorner ? up : corner;
      }
      out[to + x] = rows[from + x] + guess;
    }
  }
  return out;
}

/** La transparencia de cada píxel, un byte por píxel, o nada si es opaca del todo. */
function alphaOf(png: Png, stride: number): Uint8Array | null {
  let alpha: Uint8Array;
  if (png.type === 3) {
    if (!png.transparency) return null;
    const line = Math.ceil((png.width * png.depth) / 8);
    const packed = unfilter(png.rows, line, png.height);
    const mask = (1 << png.depth) - 1;
    alpha = new Uint8Array(png.width * png.height);
    for (let y = 0, i = 0; y < png.height; y += 1)
      for (let x = 0; x < png.width; x += 1, i += 1) {
        const bit = x * png.depth;
        const index = (packed[y * line + (bit >> 3)] >> (8 - png.depth - (bit & 7))) & mask;
        alpha[i] = png.transparency[index] ?? 255;
      }
  } else if (png.type >= 4) {
    alpha = unfilter(pick(png, stride, [stride - png.depth / 8]), png.width, png.height);
  } else return null;
  return alpha.some((a) => a < 255) ? alpha : null;
}

/** Un XObject ya registrado, con la forma que esperan `drawImage` y los demás. */
export async function asImage(doc: PDFDocument, ref: PDFRef, width: number, height: number): Promise<PDFImage> {
  const embedder = Object.assign(Object.create(PngEmbedder.prototype), {
    width,
    height,
    embedIntoContext: async () => ref,
  });
  const image = PDFImage.of(ref, doc, embedder as PngEmbedder);
  await image.embed();
  return image;
}

/** El PNG sin pérdida y con su perfil de color. */
export async function embedPng(doc: PDFDocument, bytes: Uint8Array): Promise<PDFImage> {
  const png = readPng(bytes);
  // Entrelazado o con un color que hace de transparente: pocos, y pdf-lib los resuelve punto a punto.
  if (!png || png.interlaced || (png.transparency && png.type !== 3)) {
    const image = await doc.embedPng(bytes);
    await image.embed();
    const ref = png && profileRef(doc, png.icc, 3);
    if (ref)
      doc.context.lookup(image.ref, PDFStream).dict.set(PDFName.of("ColorSpace"), doc.context.obj(["ICCBased", ref]));
    return image;
  }
  const { context } = doc;
  const { width, height, type } = png;
  const colors = type === 2 || type === 6 ? 3 : 1;
  const bytesPer = png.depth / 8;
  const stride = CHANNELS[type] * bytesPer;
  const whole = type <= 3 && png.depth <= 8;
  const depth = whole ? png.depth : 8;
  const data = whole
    ? png.rows
    : pick(
        png,
        stride,
        Array.from({ length: colors }, (_, k) => k * bytesPer),
      );
  const base = colourSpace(doc, png.icc, type === 3 ? 3 : colors);
  const palette = png.palette && context.register(context.flateStream(png.palette));
  const alpha = alphaOf(png, stride);
  const common = { Type: "XObject", Subtype: "Image", Width: width, Height: height };
  const mask =
    alpha && context.register(context.flateStream(alpha, { ...common, ColorSpace: "DeviceGray", BitsPerComponent: 8 }));
  const ref = context.register(
    context.stream(zlibSync(data, { level: 6 }), {
      ...common,
      BitsPerComponent: depth,
      ColorSpace: type === 3 ? ["Indexed", base, png.palette!.length / 3 - 1, palette] : base,
      Filter: "FlateDecode",
      DecodeParms: { Predictor: 15, Colors: colors, BitsPerComponent: depth, Columns: width },
      ...(mask ? { SMask: mask } : {}),
    }),
  );
  return asImage(doc, ref, width, height);
}

// ——— Foto derecha ———

/** Matriz que coloca la foto guardada en el cuadro de 1 × 1 en el que se ve derecha (orientaciones EXIF 2 a 8). */
const UPRIGHT: Record<number, string> = {
  2: "-1 0 0 1 1 0",
  3: "-1 0 0 -1 1 1",
  4: "1 0 0 -1 0 1",
  5: "0 -1 -1 0 1 1",
  6: "0 -1 1 0 0 1",
  7: "0 1 1 0 0 0",
  8: "0 1 -1 0 1 0",
};

/**
 * Un JPEG o un PNG (se mira el contenido, no la extensión), derecho según su EXIF. Una foto girada va dentro de un
 * formulario de 1 × 1, que se dibuja igual que una imagen.
 */
export async function embedPhoto(doc: PDFDocument, bytes: Uint8Array): Promise<PDFImage> {
  if (sniffImage(bytes) === "png") return embedPng(doc, bytes);
  const image = await embedJpeg(doc, bytes);
  const orientation = exifOrientation(extractExif(bytes));
  const matrix = UPRIGHT[orientation];
  if (!matrix) return image;
  const { context } = doc;
  const form = context.flateStream(`q ${matrix} cm /Im0 Do Q`, {
    Type: "XObject",
    Subtype: "Form",
    BBox: [0, 0, 1, 1],
    Resources: { XObject: { Im0: image.ref } },
  });
  const [w, h] = orientation > 4 ? [image.height, image.width] : [image.width, image.height];
  return asImage(doc, context.register(form), w, h);
}
