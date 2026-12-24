// Arreglos antes y durante la lectura de un TIFF (D-418): etiquetas que algunos programas escriben mal, BigTIFF, y lo que
// UTIF no hace o hace mal. Todo se añade alrededor de UTIF, que no se modifica.
import UTIF, { type IFD } from "utif2";

import { ToolError } from "./common";
import { fax, lzw } from "./tiff-fax-lzw";

type Bytes = Uint8Array<ArrayBuffer>;
type Decompress = (
  img: IFD,
  ifds: IFD[] | undefined,
  data: Uint8Array,
  off: number,
  len: number,
  cmpr: number,
  tgt: Uint8Array,
  toff: number,
  fo: number,
  w: number,
  h: number,
) => void;

interface JpegDecoder {
  width: number;
  height: number;
  parse(bytes: Uint8Array): void;
  getData(options: Record<string, unknown>): Uint8Array;
}
const lib = UTIF as unknown as { decode: { _decompress: Decompress }; JpegDecoder: new () => JpegDecoder };

const get = (ifd: IFD, tag: number) => ifd[`t${tag}`] as number[] | undefined;
const set = (ifd: IFD, tag: number, values: number[]) => void ((ifd as Record<string, unknown>)[`t${tag}`] = values);

const REVERSED = Uint8Array.from({ length: 256 }, (_, v) => {
  let out = 0;
  for (let k = 0; k < 8; k += 1) if (v & (1 << k)) out |= 128 >> k;
  return out;
});
/** Compresiones de bytes. Las de JPEG no miran el orden de los bits. */
const BYTEWISE = new Set([1, 5, 8, 32773, 32946]);
const FAX = new Set([2, 3, 4]);
const [HORIZONTAL, FLOATING] = [2, 3];

/** Deshace el predictor de 32 o 64 bits y el de decimales de Photoshop, que UTIF no conoce. */
function unpredict(row: Uint8Array, predictor: number, size: number, channels: number, little: boolean): void {
  if (predictor === FLOATING) {
    // Diferencias byte a byte, y los bytes de cada número repartidos por planos, primero los de más peso.
    for (let i = channels; i < row.length; i += 1) row[i] = (row[i] + row[i - channels]) & 255;
    const planes = row.slice();
    const count = row.length / size;
    for (let i = 0; i < count; i += 1)
      for (let k = 0; k < size; k += 1) row[i * size + (little ? size - 1 - k : k)] = planes[k * count + i];
    return;
  }
  for (let i = size * channels; i + size <= row.length; i += size) {
    let carry = 0;
    for (let k = 0; k < size; k += 1) {
      const at = i + (little ? k : size - 1 - k);
      carry += row[at] + row[at - size * channels];
      row[at] = carry & 255;
      carry >>= 8;
    }
  }
}

const decompress = lib.decode._decompress;
lib.decode._decompress = (img, ifds, data, off, len, cmpr, tgt, toff, fo, w, h) => {
  const bits = get(img, 258)?.[0] ?? 1;
  const channels = get(img, 277)?.[0] ?? 1;
  const predictor = get(img, 317)?.[0] ?? 1;
  const mine = predictor === FLOATING || (predictor === HORIZONTAL && bits > 16);
  const page = mine ? ({ ...img, t317: [1] } as IFD) : img;
  let strip = data.subarray(off, off + len);
  if (fo === 2 && (FAX.has(cmpr) || BYTEWISE.has(cmpr))) strip = strip.map((v) => REVERSED[v]);
  if (FAX.has(cmpr)) {
    if (bits !== 1 || channels !== 1) throw new ToolError("CORRUPT_FILE", "TIFF");
    const mixed = Boolean((get(img, 292)?.[0] ?? 0) & 1);
    try {
      fax(strip, tgt, toff, w, h, cmpr, mixed);
    } catch (e) {
      if (cmpr !== 3 || mixed) throw e;
      tgt.fill(0, toff, toff + Math.ceil(w / 8) * h); // hay programas que llaman grupo 3 a la compresión 2
      fax(strip, tgt, toff, w, h, 2, false);
    }
    return;
  }
  if (cmpr === 5) {
    lzw(strip, tgt, toff);
    decompress(page, ifds, data, off, 0, 1, tgt, toff, 1, w, h); // UTIF deshace las diferencias entre puntos
  } else if (BYTEWISE.has(cmpr)) decompress(page, ifds, strip.slice(), 0, strip.length, cmpr, tgt, toff, 1, w, h);
  else decompress(page, ifds, data, off, len, cmpr, tgt, toff, fo, w, h);
  if (!mine || bits % 8) return;
  // UTIF ya ha pasado los de 16 bits a la izquierda el byte bajo; los de decimales van en otro orden y hay que deshacerlo.
  const line = (bits / 8) * channels * w;
  const little = Boolean((img as { isLE?: boolean }).isLE);
  for (let y = 0; y < h && toff + (y + 1) * line <= tgt.length; y += 1) {
    const row = tgt.subarray(toff + y * line, toff + (y + 1) * line);
    if (bits === 16 && !little) for (let i = 0; i + 1 < row.length; i += 2) [row[i], row[i + 1]] = [row[i + 1], row[i]];
    unpredict(row, predictor, bits / 8, channels, little || bits === 16);
  }
};

const SIZES: Record<number, number> = {
  1: 1,
  2: 1,
  3: 2,
  4: 4,
  5: 8,
  6: 1,
  7: 1,
  8: 2,
  9: 4,
  10: 8,
  11: 4,
  12: 8,
  13: 4,
};
const WIDE = new Set([16, 17, 18]); // LONG8, SLONG8 e IFD8
/** No se usan: las que apuntan a otros índices y las capas de Photoshop (37724), a veces cientos de megas. */
const UNUSED = new Set([330, 34665, 34853, 37500, 37724, 40965, 50740, 61440]);
const [MAX_PAGES, MAX_TAGS] = [10_000, 4096];

/**
 * El TIFF con índices nuevos al final, ya comprobados; los datos no se mueven. Sirve para dos cosas: un BigTIFF (planos,
 * mapas y escaneos grandes) pasa a ser corriente, y uno dañado no llega a UTIF con una etiqueta de miles de millones de
 * valores, que agotaba la memoria, ni con páginas en círculo, que no terminaban nunca. Los índices secundarios (Exif,
 * miniaturas), que no se usan, no se copian.
 */
export function soundTiff(bytes: Uint8Array): Bytes {
  const little = bytes[0] === 0x49;
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (bytes.length < 16) throw new ToolError("CORRUPT_FILE", "TIFF");
  const big = view.getUint16(2, little) === 43;
  const long = (at: number) => (big ? Number(view.getBigUint64(at, little)) : view.getUint32(at, little));
  const [word, head, entry] = big ? [8, 8, 20] : [4, 2, 12];
  const inside = (at: number, size: number) => at >= 0 && at + size <= bytes.length;

  const pages: [number, number, number, Uint8Array][][] = [];
  const seen = new Set<number>();
  for (let at = long(big ? 8 : 4); at && !seen.has(at) && inside(at, head) && seen.size < MAX_PAGES;) {
    seen.add(at);
    const count = big ? long(at) : view.getUint16(at, little);
    if (count > MAX_TAGS || !inside(at + head, count * entry)) break;
    const entries: [number, number, number, Uint8Array][] = [];
    for (let k = 0; k < count; k += 1) {
      const from = at + head + k * entry;
      const [tag, type, n] = [view.getUint16(from, little), view.getUint16(from + 2, little), long(from + 4)];
      const size = WIDE.has(type) ? 8 : SIZES[type];
      if (!size || !n || UNUSED.has(tag)) continue;
      const place = n * size > word ? long(from + 4 + word) : from + 4 + word;
      if (!inside(place, n * size)) continue;
      let raw = bytes.subarray(place, place + n * size);
      if (WIDE.has(type)) {
        const short = new DataView(new ArrayBuffer(n * 4));
        for (let i = 0; i < n; i += 1)
          short.setUint32(i * 4, Math.min(Number(view.getBigUint64(place + i * 8, little)), 0xffffffff), little);
        raw = new Uint8Array(short.buffer);
      }
      entries.push([tag, WIDE.has(type) ? 4 : type, n, raw]);
    }
    if (entries.length) pages.push(entries);
    const next = at + head + count * entry;
    at = inside(next, word) ? long(next) : 0;
  }
  if (!pages.length) throw new ToolError("CORRUPT_FILE", "TIFF");

  const padded = (raw: Uint8Array) => (raw.length > 4 ? raw.length + (raw.length % 2) : 0);
  const room = (page: (typeof pages)[number]) => 6 + page.reduce((sum, [, , , raw]) => sum + 12 + padded(raw), 0);
  const first = bytes.length + (bytes.length % 2);
  const end = pages.reduce((sum, page) => sum + room(page), first);
  if (end > 0xffffffff) throw new ToolError("CORRUPT_FILE", "TIFF"); // un BigTIFF de más de 4 GB no cabe en el navegador
  const out = new Uint8Array(end);
  const write = new DataView(out.buffer);
  out.set(bytes);
  write.setUint16(2, 42, little);
  write.setUint32(4, first, little);
  let at = first;
  pages.forEach((page, p) => {
    write.setUint16(at, page.length, little);
    let free = at + 6 + page.length * 12;
    page.forEach(([tag, type, n, raw], k) => {
      const to = at + 2 + k * 12;
      write.setUint16(to, tag, little);
      write.setUint16(to + 2, type, little);
      write.setUint32(to + 4, n, little);
      if (raw.length > 4) write.setUint32(to + 8, free, little);
      out.set(raw, raw.length > 4 ? free : to + 8);
      free += padded(raw);
    });
    write.setUint32(at + 2 + page.length * 12, p + 1 < pages.length ? free : 0, little);
    at = free;
  });
  return out;
}

/**
 * Las tiras o teselas de una página están en el archivo. Si le falta el final (una descarga cortada), UTIF seguía leyendo
 * bytes que no existen: a veces minutos, y luego daba media imagen sin decirlo.
 */
export function checkStrips(ifd: IFD, length: number): void {
  const tiled = get(ifd, 322) !== undefined;
  const [starts, sizes] = [get(ifd, tiled ? 324 : 273) ?? [], get(ifd, tiled ? 325 : 279) ?? []];
  const [width, height, bits, channels] = [256, 257, 258, 277].map((tag) => get(ifd, tag)?.[0] ?? 1);
  const [wide, rows] = tiled
    ? [get(ifd, 322)![0], get(ifd, 323)?.[0] ?? 0]
    : [width, Math.min(get(ifd, 278)?.[0] || height, height)];
  const planar = get(ifd, 284)?.[0] === 2 && channels > 1;
  const down = Math.ceil(height / rows);
  const pieces = Math.ceil(width / wide) * down * (planar ? channels : 1);
  let sound = starts.length > 0 && wide > 0 && rows > 0 && (!tiled || starts.length >= pieces);
  if (bits > 64 || channels > 1000) sound = false;
  if (sound && (get(ifd, 259)?.[0] ?? 1) === 1) {
    // Sin comprimir se sabe cuánto ocupa cada una; el tamaño escrito, a veces mucho mayor, no importa.
    const line = Math.ceil((wide * bits * (planar ? 1 : channels)) / 8);
    starts.forEach((at, i) => {
      const last = !tiled && i % down === down - 1;
      if (i < pieces && at + line * (last ? height - (down - 1) * rows : rows) > length) sound = false;
      sizes[i] = Math.min(sizes[i], line * rows);
    });
  } else if (starts.some((at, i) => at + sizes[i] > length)) sound = false;
  if (!sound) throw new ToolError("CORRUPT_FILE", "TIFF");
}

/** Etiquetas que faltan o están mal, como las corrige libtiff. */
export function mendTags(ifd: IFD, length: number): void {
  const photometric = get(ifd, 262)?.[0];
  if (!get(ifd, 277)) {
    const bits = get(ifd, 258)?.length ?? 1;
    const guess = photometric === 2 || photometric === 6 ? 3 : photometric === 5 ? 4 : 1;
    set(ifd, 277, [Math.max(bits, guess)]);
  }
  if (photometric === undefined) set(ifd, 262, [(get(ifd, 277)?.[0] ?? 1) >= 3 ? 2 : 1]);
  if (get(ifd, 322) && !get(ifd, 324) && get(ifd, 273)) {
    set(ifd, 324, get(ifd, 273)!);
    if (get(ifd, 279)) set(ifd, 325, get(ifd, 279)!);
  }
  const [places, counts] = get(ifd, 324) ? [324, 325] : [273, 279];
  const starts = get(ifd, places);
  if (starts && !(get(ifd, counts)?.length === starts.length && get(ifd, counts)!.every((v) => v > 0))) {
    // Sin el tamaño de las tiras (escáneres que escriben 0): cada una acaba donde empieza la siguiente.
    const sorted = [...new Set(starts)].sort((a, b) => a - b);
    const next = new Map(sorted.map((v, i) => [v, sorted[i + 1] ?? length]));
    const known = get(ifd, counts) ?? [];
    const until = (v: number) => next.get(v)!;
    set(
      ifd,
      counts,
      starts.map((v, i) => known[i] || Math.max(0, until(v) - v)),
    );
  }
  const colours = get(ifd, 320);
  // Paletas escritas de 0 a 255, en vez de hasta 65.535: el documento salía en negro.
  if (photometric === 3 && colours?.length && colours.every((v) => v < 256))
    set(
      ifd,
      320,
      colours.map((v) => v * 257),
    );
  if (photometric === 2 && get(ifd, 259)?.[0] === 7) {
    // Un JPEG guardado en RGB: esta marca (Adobe, sin transformación) evita que se tome por YCbCr y salga en rosa.
    const tables = get(ifd, 347) ?? [0xff, 0xd8, 0xff, 0xd9];
    const adobe = [0xff, 0xee, 0, 14, 0x41, 0x64, 0x6f, 0x62, 0x65, 0, 100, 0, 0, 0, 0, 0];
    set(ifd, 347, [0xff, 0xd8, ...adobe, ...Array.from(tables).slice(2)]);
  }
}

/**
 * Los JPEG «antiguos» de Imaging para Windows (Wang, Kodak): las tablas van en un sitio y los datos, en las tiras. Cada tira
 * se comprimió por su cuenta, así que entre dos va una marca de reinicio, como hace libtiff.
 */
export function oldJpeg(bytes: Uint8Array, ifd: IFD): Uint8Array | null {
  const [at, size] = [get(ifd, 513)?.[0] ?? 0, get(ifd, 514)?.[0] ?? 0];
  const [starts, counts] = [get(ifd, 273) ?? [], get(ifd, 279) ?? []];
  if (get(ifd, 259)?.[0] !== 6 || !at || !size || bytes[at] !== 0xff || bytes[at + 1] !== 0xd8) return null;
  if (starts.some((s) => (s < at + size && s >= at) || (bytes[s] === 0xff && bytes[s + 1] === 0xd8))) return null; // va entero
  let head = bytes.slice(at, at + size);
  if (head[head.length - 2] === 0xff && head[head.length - 1] === 0xd9) head = head.subarray(0, -2);
  const frame = head.findIndex((v, i) => v === 0xff && head[i + 1] >= 0xc0 && head[i + 1] <= 0xc2);
  if (frame < 0) return null;
  const [width, height] = [get(ifd, 256)![0], get(ifd, 257)![0]];
  head.set([height >> 8, height & 255], frame + 5);
  const sampling = head[frame + 9] === 1 ? 0x11 : head[frame + 11];
  const across = Math.ceil(width / (8 * (sampling >> 4)));
  const every = across * Math.ceil((get(ifd, 278)?.[0] ?? height) / (8 * (sampling & 15)));
  const parts: Uint8Array[] = [head];
  if (starts.length > 1) parts.push(Uint8Array.of(0xff, 0xdd, 0, 4, every >> 8, every & 255));
  starts.forEach((s, i) => {
    if (i) parts.push(Uint8Array.of(0xff, 0xd0 + ((i - 1) % 8)));
    parts.push(bytes.subarray(s, s + counts[i]));
  });
  const jpeg = new Uint8Array(parts.reduce((sum, p) => sum + p.length, 0));
  let to = 0;
  for (const part of parts) {
    jpeg.set(part, to);
    to += part.length;
  }
  const decoder = new lib.JpegDecoder();
  decoder.parse(jpeg);
  if (decoder.width !== width || decoder.height !== height) return null;
  return decoder.getData({ width, height });
}
