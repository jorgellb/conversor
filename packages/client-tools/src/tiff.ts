// TIFF a RGBA (D-375). UTIF descomprime; las muestras se interpretan aquí, porque su conversión fallaba o se equivocaba con
// el CMYK (usa `window`, que no existe en un worker), los planos separados, el gris de 2 y 4 bits o con transparencia, los
// canales extra de Photoshop y el Lab, y no miraba el perfil de color. El CMYK y los perfiles los convierte PDFium.
import { PDFDocument } from "@cantoo/pdf-lib";
import UTIF, { type IFD } from "utif2";

import { ToolError } from "./common";
import { asImage, colourSpace, usefulProfile } from "./incrustar";
import { checkPixels, orient, rgba, type Rgba } from "./rasters";
import type { PdfRenderer } from "./render";
import { checkStrips, mendTags, oldJpeg, soundTiff } from "./tiff-arreglos";

// UTIF pide los JPEG de dentro siempre en RGB: los grises y los CMYK ocupaban otro sitio que el que esperaba.
interface JpegDecoder {
  getData(options: Record<string, unknown>): Uint8Array;
}
const jpeg = (UTIF as unknown as { JpegDecoder: { prototype: JpegDecoder } }).JpegDecoder.prototype;
const jpegData = jpeg.getData;
jpeg.getData = function (this: JpegDecoder, options) {
  return jpegData.call(this, { ...options, forceRGB: false, isSourcePDF: true }); // los de tres canales salen en RGB igualmente
};

/** Compresiones que UTIF conoce. Con otra (ZSTD, WebP, JPEG 2000, LZMA) solo lo anota y daba una imagen en negro. */
const COMPRESSIONS = new Set([1, 2, 3, 4, 5, 6, 7, 8, 9, 32767, 32773, 32809, 32946, 34316, 34676, 34713, 34892]);

const list = (ifd: IFD, tag: number) => (ifd[`t${tag}`] as number[] | undefined) ?? [];
const num = (ifd: IFD, tag: number, otherwise = 0) => Number(list(ifd, tag)[0] ?? otherwise);

export interface TiffPages {
  buffer: ArrayBuffer;
  pages: IFD[];
}

export function tiffPages(source: Uint8Array): TiffPages {
  const { buffer } = soundTiff(source);
  let ifds: IFD[];
  try {
    ifds = UTIF.decode(buffer);
  } catch {
    throw new ToolError("CORRUPT_FILE", "TIFF");
  }
  // Fuera las miniaturas y versiones reducidas (NewSubfileType con el bit 0).
  const pages = ifds.filter((ifd) => !(num(ifd, 254) & 1) && num(ifd, 256) > 0 && num(ifd, 257) > 0);
  if (!pages.length) throw new ToolError("CORRUPT_FILE", "TIFF");
  // Los datos acaban donde acababa el archivo: detrás van los índices nuevos.
  for (const page of pages) mendTags(page, source.length);
  for (const page of pages) Object.assign(page, { dataEnd: source.length });
  return { buffer, pages };
}

const [WHITE_IS_ZERO, CMYK, CIELAB, ICCLAB] = [0, 5, 8, 9];
/** Canales de color de cada interpretación que se resuelve aquí. */
const CHANNELS: Record<number, number> = { [WHITE_IS_ZERO]: 1, 1: 1, 2: 3, [CMYK]: 4, [CIELAB]: 3, [ICCLAB]: 3 };

interface Samples {
  width: number;
  height: number;
  photometric: number;
  channels: number;
  /** 8 bits por canal, intercalados y sin la transparencia. */
  data: Uint8Array;
  alpha: Uint8Array | null;
}

/** Un canal (o todos, si `count` es más de uno) a 8 bits. Con 16 bits, UTIF deja primero el byte bajo. */
function spread(raw: Uint8Array, width: number, height: number, bits: number, count: number): Uint8Array {
  const perLine = width * count;
  if (bits === 8) return raw.subarray(0, perLine * height);
  const out = new Uint8Array(perLine * height);
  if (bits === 16) {
    for (let i = 0; i < out.length; i += 1) out[i] = raw[2 * i + 1];
    return out;
  }
  const line = Math.ceil((perLine * bits) / 8);
  const max = 2 ** bits - 1;
  for (let y = 0; y < height; y += 1)
    for (let x = 0; x < perLine; x += 1) {
      const bit = x * bits;
      const at = y * line + (bit >> 3);
      const window = (raw[at] << 16) | (raw[at + 1] << 8) | raw[at + 2]; // hasta 16 bits, empiece donde empiece
      out[y * perLine + x] = Math.round((((window >> (24 - bits - (bit & 7))) & max) * 255) / max);
    }
  return out;
}

const [UNSIGNED, SIGNED, FLOAT, UNKNOWN] = [1, 2, 3, 4];

/** Lee un número de más de 8 bits. UTIF ya deja los de 16 con el byte bajo primero; los demás van como en el archivo. */
function reader(raw: Uint8Array, bits: number, format: number, little: boolean): (i: number) => number {
  const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
  const size = bits / 8;
  const low = little || bits === 16;
  if (format === FLOAT && bits === 32) return (i) => view.getFloat32(i * 4, low);
  if (format === FLOAT && bits === 64) return (i) => view.getFloat64(i * 8, low);
  const whole = (i: number) => {
    let v = 0;
    for (let k = 0; k < size; k += 1) v = v * 256 + raw[i * size + (low ? size - 1 - k : k)];
    return v;
  };
  if (format === FLOAT) {
    // 16 bits (OpenEXR, cámaras) y 24 (Photoshop): signo, exponente y mantisa.
    const [fraction, bias, top] = bits === 16 ? [1024, 15, 31] : [65536, 63, 127];
    return (i) => {
      const v = whole(i);
      const sign = v >= 2 ** (bits - 1) ? -1 : 1;
      const exponent = Math.floor(v / fraction) & top;
      const rest = v % fraction;
      if (exponent === top) return rest ? NaN : sign * Infinity;
      return sign * (exponent ? 2 ** (exponent - bias) * (1 + rest / fraction) : 2 ** (1 - bias) * (rest / fraction));
    };
  }
  return format === SIGNED ? (i) => (whole(i) >= 2 ** (bits - 1) ? whole(i) - 2 ** bits : whole(i)) : whole;
}

/**
 * Decimales y enteros de medir (mapas de alturas, cámaras científicas, Photoshop en 32 bits) a 8 bits, como en el servidor:
 * de 0 a 1 o de 0 a 255 van tal cual; los demás, de su mínimo a su máximo. Donde no hay dato, blanco.
 */
function measured(planes: Uint8Array[], ifd: IFD, channels: number, little: boolean): Uint8Array {
  const [count, perPixel] = [num(ifd, 256) * num(ifd, 257), num(ifd, 277, 1)];
  const [bits, format] = [num(ifd, 258, 1), num(ifd, 339, 1)];
  const reads = planes.map((plane) => reader(plane, bits, format, little));
  const at =
    planes.length > 1 ? (i: number, k: number) => reads[k](i) : (i: number, k: number) => reads[0](i * perPixel + k);
  const missing = Number.parseFloat(String(ifd.t42113 ?? "")); // GDAL
  const valid = (v: number) =>
    Number.isFinite(v) && !(v === missing || Math.abs(v - missing) <= Math.abs(missing) * 1e-6);
  let [low, high] = [Infinity, -Infinity];
  for (let i = 0; i < count; i += 1)
    for (let k = 0; k < channels; k += 1) {
      const v = at(i, k);
      if (!valid(v)) continue;
      if (v < low) low = v;
      if (v > high) high = v;
    }
  let scale = high > low ? 255 / (high - low) : 1;
  if (low >= 0 && high <= 1 && format === FLOAT) [low, scale] = [0, 255];
  else if (low >= 0 && high <= 255) [low, scale] = [0, 1];
  else if (low >= 0 && high <= 65535 && format !== FLOAT && bits > 16) [low, scale] = [0, 1 / 257];
  const full = format === FLOAT ? 1 : 2 ** (format === SIGNED ? bits - 1 : bits) - 1;
  const out = new Uint8Array(count * perPixel);
  for (let i = 0; i < count; i += 1)
    for (let k = 0; k < perPixel; k += 1) {
      const v = at(i, k);
      const shown = k < channels ? (valid(v) ? (v - low) * scale : 255) : (v / full) * 255;
      out[i * perPixel + k] = Math.max(0, Math.min(255, Math.round(shown)));
    }
  return out;
}

/** Las muestras de la página, ya descomprimidas, o nada si es un caso que resuelve UTIF (paleta, YCbCr, RAW). */
function samplesOf(buffer: ArrayBuffer, ifd: IFD): Samples | null {
  const [width, height, bits, perPixel] = [num(ifd, 256), num(ifd, 257), num(ifd, 258, 1), num(ifd, 277, 1)];
  const [compression, format] = [num(ifd, 259, 1), num(ifd, 339, 1)];
  const same = list(ifd, 258).every((b) => b === bits);
  const plain = same && bits <= 16 && (format === UNSIGNED || format === UNKNOWN);
  const measure =
    same &&
    compression !== 7 &&
    ((format === FLOAT && [16, 24, 32, 64].includes(bits)) ||
      (format === SIGNED && [16, 32].includes(bits)) ||
      (format === UNSIGNED && [24, 32].includes(bits)));
  const known = CHANNELS[num(ifd, 262, 1)] !== undefined;
  // UTIF solo deshace las diferencias entre bytes enteros.
  if (known && num(ifd, 317, 1) !== 1 && bits % 8) throw new ToolError("UNSUPPORTED_FORMAT", "TIFF");
  const raw: Uint8Array[] = [];
  let all: Uint8Array | null = null;
  if (num(ifd, 284, 1) === 2 && perPixel > 1 && known && (plain || measure)) {
    // Un plano por canal: se descomprimen como páginas de gris y se intercalan.
    const parts = (tag: number, k: number) => {
      const values = list(ifd, tag);
      const each = values.length / perPixel;
      return values.slice(k * each, (k + 1) * each);
    };
    all = new Uint8Array(width * height * perPixel);
    for (let k = 0; k < perPixel; k += 1) {
      const plane = { ...ifd, t258: [bits], t262: [1], t277: [1], t284: [1] } as IFD;
      for (const tag of [273, 279, 324, 325]) if (ifd[`t${tag}`]) plane[`t${tag}`] = parts(tag, k);
      UTIF.decodeImage(buffer, plane);
      raw.push(plane.data);
      if (measure) continue;
      const one = spread(plane.data, width, height, bits, 1);
      for (let i = 0; i < one.length; i += 1) all[i * perPixel + k] = one[i];
    }
  } else {
    const old = oldJpeg(new Uint8Array(buffer), ifd);
    if (old) Object.assign(ifd, { data: old, width, height, ...(perPixel === 3 && { t262: [2] }) });
    else UTIF.decodeImage(buffer, ifd);
    if (!plain && !measure) return null;
    raw.push(ifd.data);
    if (plain) all = spread(ifd.data, width, height, bits, perPixel);
  }
  const photometric = num(ifd, 262, 1); // después de descomprimir: un JPEG en YCbCr ya es RGB
  const channels = CHANNELS[photometric];
  if (!channels || perPixel < channels || (photometric === CMYK && num(ifd, 332, 1) !== 1)) return null;
  const little = new Uint8Array(buffer, 0, 1)[0] === 0x49;
  if (measure) all = measured(raw, ifd, channels, little);
  if (!all) return null;

  let alpha: Uint8Array | null = null;
  let premultiplied = false;
  let data = all;
  if (perPixel > channels) {
    // Solo es transparencia si lo dice. Los demás canales extra (selecciones, tintas de Photoshop) no se ven.
    const extras = list(ifd, 338);
    const which = extras.length ? extras.findIndex((v) => v === 1 || v === 2) : 0;
    premultiplied = extras[which] === 1;
    const count = width * height;
    data = new Uint8Array(count * channels);
    if (which >= 0) alpha = new Uint8Array(count);
    for (let i = 0; i < count; i += 1) {
      for (let k = 0; k < channels; k += 1) data[i * channels + k] = all[i * perPixel + k];
      if (alpha) alpha[i] = all[i * perPixel + channels + which];
    }
    if (!extras.length && alpha!.every((a) => a === 0)) alpha = null; // sin decir qué es y todo a cero: relleno
  } else if (photometric === WHITE_IS_ZERO && data.buffer === ifd.data?.buffer) data = data.slice();
  if (photometric === WHITE_IS_ZERO) for (let i = 0; i < data.length; i += 1) data[i] = 255 - data[i];
  if (alpha && premultiplied)
    for (let i = 0; i < data.length; i += 1) {
      const a = alpha[Math.floor(i / channels)];
      if (a) data[i] = Math.min(255, Math.round((data[i] * 255) / a));
    }
  return { width, height, photometric, channels, data, alpha };
}

const gamma = (v: number) => 255 * (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055);

/** Lab (D50) a sRGB. En el CIELab de TIFF, a y b llevan signo; en el ICCLab, un desplazamiento de 128. */
function fromLab(data: Uint8Array, at: number, signed: boolean): [number, number, number] {
  const shift = (v: number) => (signed ? (v << 24) >> 24 : v - 128);
  const fy = ((data[at] * 100) / 255 + 16) / 116;
  const cube = (t: number) => (t > 6 / 29 ? t ** 3 : 3 * (6 / 29) ** 2 * (t - 4 / 29));
  const x = 0.9642 * cube(fy + shift(data[at + 1]) / 500);
  const y = cube(fy);
  const z = 0.8249 * cube(fy - shift(data[at + 2]) / 200);
  // XYZ con blanco D50 a RGB lineal con blanco D65 (adaptación de Bradford).
  return [
    gamma(3.1338561 * x - 1.6168667 * y - 0.4906146 * z),
    gamma(-0.9787684 * x + 1.9161415 * y + 0.033454 * z),
    gamma(0.0719453 * x - 0.2289914 * y + 1.4052427 * z),
  ];
}

/** Colores por canal de la rejilla: pasos exactos de 1, 5 y 15 niveles sobre 255. */
const GRID: Record<number, number> = { 1: 256, 3: 52, 4: 18 };

/**
 * Los colores que enseña un lector de PDF, con el perfil del TIFF o, si es CMYK sin perfil, con el habitual: PDFium convierte
 * una rejilla de colores y los de la imagen se interpolan entre los vecinos. Convertir así 48 MP tarda unos segundos; con
 * la imagen entera eran 32, y 1 GB de memoria.
 */
async function managed(s: Samples, icc: Uint8Array | null, renderer: PdfRenderer, out: Rgba): Promise<void> {
  const { channels, data } = s;
  const side = GRID[channels];
  const step = 255 / (side - 1);
  const strides = Array.from({ length: channels }, (_, k) => side ** (channels - 1 - k));
  const width = channels === 4 ? side * side : side;
  const height = side ** channels / width;
  const nodes = new Uint8Array(side ** channels * channels);
  for (let i = 0; i < side ** channels; i += 1)
    for (let k = 0; k < channels; k += 1) nodes[i * channels + k] = (Math.floor(i / strides[k]) % side) * step;

  const doc = await PDFDocument.create();
  const image = doc.context.stream(nodes, {
    Type: "XObject",
    Subtype: "Image",
    Width: width,
    Height: height,
    BitsPerComponent: 8,
    ColorSpace: colourSpace(doc, icc, channels),
  });
  doc
    .addPage([width, height])
    .drawImage(await asImage(doc, doc.context.register(image), width, height), { width, height });
  const pdf = await renderer.open(await doc.save());
  let table: Uint8ClampedArray | Uint8Array;
  try {
    const shown = await pdf.render(0, 1);
    if (shown.width !== width || shown.height !== height) throw new ToolError("INTERNAL", "Colores del TIFF");
    table = shown.data;
  } finally {
    pdf.close();
  }

  // Interpolación por símplex: del vértice de abajo se avanza por el canal que más se aleja, luego por el siguiente…
  const cell = Uint8Array.from({ length: 256 }, (_, v) => Math.min(side - 2, Math.floor(v / step)));
  const rest = Uint8Array.from({ length: 256 }, (_, v) => v - cell[v] * step);
  const order = new Uint8Array(channels);
  const far = new Uint8Array(channels);
  for (let i = 0, o = 0; i < data.length; i += channels, o += 4) {
    let node = 0;
    for (let k = 0; k < channels; k += 1) {
      const v = data[i + k];
      node += cell[v] * strides[k];
      let at = k;
      for (; at > 0 && far[at - 1] < rest[v]; at -= 1) {
        far[at] = far[at - 1];
        order[at] = order[at - 1];
      }
      far[at] = rest[v];
      order[at] = k;
    }
    let weight = step - far[0];
    let r = table[node * 4] * weight;
    let g = table[node * 4 + 1] * weight;
    let b = table[node * 4 + 2] * weight;
    for (let k = 0; k < channels; k += 1) {
      node += strides[order[k]];
      weight = far[k] - (k + 1 < channels ? far[k + 1] : 0);
      if (!weight) continue;
      r += table[node * 4] * weight;
      g += table[node * 4 + 1] * weight;
      b += table[node * 4 + 2] * weight;
    }
    out.data[o] = r / step;
    out.data[o + 1] = g / step;
    out.data[o + 2] = b / step;
    out.data[o + 3] = 255;
  }
}

/** Un JPEG sin pérdida (radiografías, cámaras) no está dañado: es que no se sabe leer. Lo dice la marca de su cabecera. */
function losslessJpeg(buffer: ArrayBuffer, ifd: IFD): boolean {
  const from = num(ifd, 273) || num(ifd, 324);
  const head = new Uint8Array(buffer, from, Math.min(4096, buffer.byteLength - from));
  return num(ifd, 259) === 7 && head.some((v, i) => v === 0xff && head[i + 1] === 0xc3);
}

/** Una página en RGBA, con sus colores y derecha. */
export async function tiffPage(
  buffer: ArrayBuffer,
  ifd: IFD,
  renderer?: PdfRenderer,
  maxPixels?: number,
): Promise<Rgba> {
  checkPixels(num(ifd, 256), num(ifd, 257), maxPixels);
  // LogL y YCbCr en planos sueltos daban una imagen en blanco o con otros colores.
  const strange = num(ifd, 262) === 32844 || (num(ifd, 262) === 6 && num(ifd, 284, 1) === 2);
  if (strange || !COMPRESSIONS.has(num(ifd, 259, 1))) throw new ToolError("UNSUPPORTED_FORMAT", "TIFF");
  let s: Samples | null;
  let out: Rgba;
  checkStrips(ifd, Number(ifd.dataEnd ?? buffer.byteLength));
  try {
    s = samplesOf(buffer, ifd);
    if (s) out = rgba(s.width, s.height);
    else {
      const px = UTIF.toRGBA8(ifd);
      out = rgba(ifd.width, ifd.height, new Uint8ClampedArray(px.buffer, px.byteOffset, px.byteLength));
    }
  } catch (e) {
    if (e instanceof ToolError) throw e;
    throw new ToolError(losslessJpeg(buffer, ifd) ? "UNSUPPORTED_FORMAT" : "CORRUPT_FILE", "TIFF");
  }
  if (s) {
    const { data, channels, photometric, alpha } = s;
    const icc = list(ifd, 34675).length ? Uint8Array.from(list(ifd, 34675)) : null;
    const lab = photometric === CIELAB || photometric === ICCLAB;
    const cmyk = photometric === CMYK;
    if (renderer && !lab && (cmyk || usefulProfile(icc, channels))) await managed(s, icc, renderer, out);
    else
      for (let i = 0, o = 0; i < data.length; i += channels, o += 4) {
        if (lab) out.data.set(fromLab(data, i, photometric === CIELAB), o);
        else
          for (let k = 0; k < 3; k += 1)
            out.data[o + k] = cmyk
              ? ((255 - data[i + k]) * (255 - data[i + 3])) / 255
              : data[i + (channels === 1 ? 0 : k)];
        out.data[o + 3] = 255;
      }
    if (alpha) for (let i = 0; i < alpha.length; i += 1) out.data[i * 4 + 3] = alpha[i];
  }
  return orient(out, num(ifd, 274, 1) || 1);
}
