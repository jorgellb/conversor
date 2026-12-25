// Resolución de impresión en las imágenes exportadas: con ella, un PNG o un JPG de crear-collage se imprime a tamaño
// real (pHYs en PNG y densidad JFIF en JPEG). Sin recomprimir: solo cambian las cabeceras.

import { exifDensity, extractExif } from "./exif";

let table: Uint32Array | null = null;

/** CRC-32 de PNG (polinomio 0xEDB88320). */
export function crc32(bytes: Uint8Array): number {
  if (!table) {
    table = new Uint32Array(256);
    for (let n = 0; n < 256; n += 1) {
      let c = n;
      for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      table[n] = c >>> 0;
    }
  }
  let crc = 0xffffffff;
  for (const b of bytes) crc = table[(crc ^ b) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

const be32 = (v: number) => [(v >>> 24) & 0xff, (v >>> 16) & 0xff, (v >>> 8) & 0xff, v & 0xff];

/** PNG con un bloque pHYs (puntos por metro) para `dpi` ppp; quita el que hubiera. */
export function setPngDpi(png: Uint8Array, dpi: number): Uint8Array {
  if (png[0] !== 0x89 || png[1] !== 0x50 || png.length < 33) return png;
  const ppm = Math.round(dpi / 0.0254);
  const body = new Uint8Array([0x70, 0x48, 0x59, 0x73, ...be32(ppm), ...be32(ppm), 1]);
  const chunk = new Uint8Array([...be32(9), ...body, ...be32(crc32(body))]);
  const parts: Uint8Array[] = [png.subarray(0, 8)];
  let o = 8;
  while (o + 12 <= png.length) {
    const len = ((png[o] << 24) | (png[o + 1] << 16) | (png[o + 2] << 8) | png[o + 3]) >>> 0;
    const type = String.fromCharCode(png[o + 4], png[o + 5], png[o + 6], png[o + 7]);
    const end = o + 12 + len;
    if (type !== "pHYs") parts.push(png.subarray(o, end));
    if (type === "IHDR") parts.push(chunk);
    o = end;
  }
  const out = new Uint8Array(parts.reduce((t, p) => t + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

/** JPEG con la densidad JFIF en ppp; si no tiene cabecera JFIF, se añade una al principio. */
export function setJpegDpi(jpeg: Uint8Array, dpi: number): Uint8Array {
  if (jpeg[0] !== 0xff || jpeg[1] !== 0xd8) return jpeg;
  const d = Math.max(1, Math.min(65535, Math.round(dpi)));
  const isJfif = jpeg[2] === 0xff && jpeg[3] === 0xe0 && String.fromCharCode(...jpeg.subarray(6, 11)) === "JFIF\0";
  if (isJfif) {
    const out = jpeg.slice();
    out[13] = 1;
    out.set([d >> 8, d & 0xff, d >> 8, d & 0xff], 14);
    return out;
  }
  const app0 = new Uint8Array([
    0xff,
    0xe0,
    0,
    16,
    0x4a,
    0x46,
    0x49,
    0x46,
    0,
    1,
    1,
    1,
    d >> 8,
    d & 0xff,
    d >> 8,
    d & 0xff,
    0,
    0,
  ]);
  const out = new Uint8Array(jpeg.length + app0.length);
  out.set(jpeg.subarray(0, 2), 0);
  out.set(app0, 2);
  out.set(jpeg.subarray(2), 2 + app0.length);
  return out;
}

/**
 * Puntos por pulgada que dice la imagen, a lo ancho y a lo alto (sin girarla), si sirven para saber cuánto mide de verdad: los
 * escáneres la dicen bien, pero 72 y 96 los pone cualquier programa cuando no la sabe.
 */
export function imageDpi(b: Uint8Array): [number, number] | null {
  const believed = (x: number, y: number): [number, number] | null => {
    const [low, high] = [Math.min(x, y), Math.max(x, y)];
    return low >= 50 && high >= 100 && high <= 4800 && high <= low * 3 ? [x, y] : null;
  };
  const word = (o: number) => ((b[o] << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3]) >>> 0;
  if (b[0] === 0x89 && b[1] === 0x50) {
    for (let o = 8; o + 12 <= b.length;) {
      const type = String.fromCharCode(b[o + 4], b[o + 5], b[o + 6], b[o + 7]);
      if (type === "pHYs" && b[o + 16] === 1) return believed(word(o + 8) * 0.0254, word(o + 12) * 0.0254);
      if (type === "IDAT") break;
      o += 12 + word(o);
    }
  } else if (b[0] === 0x42 && b[1] === 0x4d && b.length > 46) {
    const le = (o: number) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0;
    return le(14) >= 40 ? believed(le(38) * 0.0254, le(42) * 0.0254) : null;
  } else if (b[0] === 0xff && b[2] === 0xff && b[3] === 0xe0 && b[13] > 0 && b[13] < 3) {
    const unit = b[13] === 2 ? 2.54 : 1;
    return believed(((b[14] << 8) | b[15]) * unit, ((b[16] << 8) | b[17]) * unit);
  }
  const declared = exifDensity(extractExif(b));
  return declared && believed(...declared);
}
