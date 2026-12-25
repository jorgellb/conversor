// Tipo real de una imagen por sus primeros bytes (nunca por la extensión) y si está animada.

import { isSvgText, svgText } from "./svgpintar";

export type SniffedImage = "jpg" | "png" | "gif" | "webp" | "bmp" | "tiff" | "ico" | "avif" | "svg";

export const IMAGE_MIME: Record<SniffedImage, string> = {
  jpg: "image/jpeg",
  png: "image/png",
  gif: "image/gif",
  webp: "image/webp",
  bmp: "image/bmp",
  tiff: "image/tiff",
  ico: "image/x-icon",
  avif: "image/avif",
  svg: "image/svg+xml",
};

function ascii(b: Uint8Array, start: number, end: number): string {
  return String.fromCharCode(...b.subarray(start, Math.min(end, b.length)));
}

export function sniffImage(b: Uint8Array): SniffedImage | null {
  if (b.length < 4) return null;
  if (b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "jpg";
  if (b[0] === 0x89 && ascii(b, 1, 4) === "PNG") return "png";
  if (ascii(b, 0, 4) === "GIF8") return "gif";
  if (ascii(b, 0, 4) === "RIFF" && ascii(b, 8, 12) === "WEBP") return "webp";
  if (ascii(b, 0, 2) === "BM" && b.length > 26) return "bmp";
  if (
    (b[0] === 0x49 && b[1] === 0x49 && (b[2] === 0x2a || b[2] === 0x2b) && b[3] === 0) ||
    (b[0] === 0x4d && b[1] === 0x4d && b[2] === 0 && (b[3] === 0x2a || b[3] === 0x2b))
  )
    return "tiff"; // el 0x2b es BigTIFF (D-418)
  if (b[0] === 0 && b[1] === 0 && b[2] === 1 && b[3] === 0 && b.length > 6 && (b[4] | (b[5] << 8)) > 0) return "ico";
  if (ascii(b, 4, 8) === "ftyp") {
    const brands = ascii(b, 8, Math.min(b.length, 8 + ((b[0] << 24) | (b[1] << 16) | (b[2] << 8) | b[3]) - 8));
    if (/avif|avis/.test(brands)) return "avif";
    return null;
  }
  // SVG: texto cuya raíz es <svg>, tras los comentarios y el DOCTYPE que pueda llevar (Illustrator mete varios KB de entidades).
  const head = svgText(b.subarray(0, 65_536));
  if (isSvgText(head) || (head.trimStart().startsWith("<") && /<svg[\s>]/i.test(head.slice(0, 4096)))) return "svg";
  return null;
}

/** GIF con varios fotogramas, WebP con ANIM o PNG animado (acTL): solo se convierte el primero. */
export function isAnimated(b: Uint8Array, kind: SniffedImage | null = sniffImage(b)): boolean {
  if (kind === "png") {
    let o = 8;
    while (o + 8 <= b.length) {
      const len = ((b[o] << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3]) >>> 0;
      const type = ascii(b, o + 4, o + 8);
      if (type === "acTL") return true;
      if (type === "IDAT" || type === "IEND") return false;
      o += 12 + len;
    }
    return false;
  }
  if (kind === "webp") {
    let o = 12;
    while (o + 8 <= b.length) {
      const type = ascii(b, o, o + 4);
      if (type === "ANIM" || type === "ANMF") return true;
      const len = (b[o + 4] | (b[o + 5] << 8) | (b[o + 6] << 16) | (b[o + 7] << 24)) >>> 0;
      o += 8 + len + (len % 2);
    }
    return false;
  }
  if (kind === "gif") return gifFrames(b) > 1;
  return false;
}

/** Una foto WEBP: con pérdida, opaca y sin animación. */
export function isWebpPhoto(b: Uint8Array): boolean {
  if (sniffImage(b) !== "webp") return false;
  const first = ascii(b, 12, 16);
  if (first === "VP8 ") return true;
  if (first !== "VP8X" || b[20] & 0x12) return false; // con transparencia (0x10) o animada (0x02)
  for (let o = 12; o + 8 <= b.length;) {
    const type = ascii(b, o, o + 4);
    if (type === "VP8 ") return true;
    if (type === "VP8L") return false;
    const len = (b[o + 4] | (b[o + 5] << 8) | (b[o + 6] << 16) | (b[o + 7] << 24)) >>> 0;
    o += 8 + len + (len % 2);
  }
  return false;
}

/** Fotogramas de un GIF recorriendo sus bloques (descriptor de imagen 0x2C). */
export function gifFrames(b: Uint8Array): number {
  if (b.length < 13) return 0;
  let o = 13;
  const flags = b[10];
  if (flags & 0x80) o += 3 * (1 << ((flags & 7) + 1));
  let frames = 0;
  const skipSubBlocks = () => {
    while (o < b.length) {
      const size = b[o];
      o += 1;
      if (size === 0) return;
      o += size;
    }
  };
  while (o < b.length) {
    const block = b[o];
    if (block === 0x3b) break;
    if (block === 0x21) {
      o += 2;
      skipSubBlocks();
    } else if (block === 0x2c) {
      frames += 1;
      if (frames > 1) return frames;
      const local = b[o + 9];
      o += 10;
      if (local & 0x80) o += 3 * (1 << ((local & 7) + 1));
      o += 1; // tamaño mínimo del código LZW
      skipSubBlocks();
    } else {
      break;
    }
  }
  return frames;
}

const u16le = (b: Uint8Array, o: number) => b[o] | (b[o + 1] << 8);
const u16be = (b: Uint8Array, o: number) => (b[o] << 8) | b[o + 1];
const u32be = (b: Uint8Array, o: number) => ((b[o] << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3]) >>> 0;
const u24le = (b: Uint8Array, o: number) => b[o] | (b[o + 1] << 8) | (b[o + 2] << 16);
const i32le = (b: Uint8Array, o: number) => b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24);

/**
 * Ancho y alto que declara la cabecera de un PNG, JPEG, GIF, WebP o BMP, sin decodificarlo: para rechazar una imagen de
 * 20 000 × 20 000 antes de pedir al navegador 1,6 GB de píxeles. `null` si no se sabe (otro formato o cabecera rota).
 */
export function imageSize(b: Uint8Array): { width: number; height: number } | null {
  const kind = sniffImage(b);
  if (kind === "png")
    return b.length >= 24 && ascii(b, 12, 16) === "IHDR" ? { width: u32be(b, 16), height: u32be(b, 20) } : null;
  if (kind === "gif") return b.length >= 10 ? { width: u16le(b, 6), height: u16le(b, 8) } : null;
  if (kind === "bmp") return { width: Math.abs(i32le(b, 18)), height: Math.abs(i32le(b, 22)) };
  if (kind === "webp") {
    if (b.length < 30) return null;
    const chunk = ascii(b, 12, 16);
    if (chunk === "VP8X") return { width: u24le(b, 24) + 1, height: u24le(b, 27) + 1 };
    if (chunk === "VP8L" && b[20] === 0x2f) {
      const bits = (b[21] | (b[22] << 8) | (b[23] << 16) | (b[24] << 24)) >>> 0;
      return { width: (bits & 0x3fff) + 1, height: ((bits >>> 14) & 0x3fff) + 1 };
    }
    if (chunk === "VP8 ") return { width: u16le(b, 26) & 0x3fff, height: u16le(b, 28) & 0x3fff };
    return null;
  }
  if (kind !== "jpg") return null;
  let o = 2;
  while (o + 9 < b.length) {
    if (b[o] !== 0xff) return null;
    const marker = b[o + 1];
    if (marker === 0xff) {
      o += 1; // relleno entre marcadores
      continue;
    }
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd8)) {
      o += 2; // marcadores sin longitud
      continue;
    }
    // SOF0–SOF15 (sin DHT, JPG ni DAC): alto y ancho.
    if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc)
      return { height: u16be(b, o + 5), width: u16be(b, o + 7) };
    o += 2 + u16be(b, o + 2);
  }
  return null;
}
