// Metadatos de HEIC, HEIF y AVIF (D-430): se borran en el sitio. Las posiciones de la imagen están escritas en el archivo
// (`iloc`), así que nada cambia de tamaño: lo borrado queda en blanco y la foto, byte a byte como estaba.
import { exifOrientation } from "./exif";
import { blankXmpGps, latin1, latin1Bytes, orientationOnlyExif, scrubGps } from "./metadata-bloques";
import type { MetadataMode, MetadataReport } from "./metadata";
import { ToolError } from "./tool-error";

interface Box {
  type: string;
  start: number;
  /** Donde empieza el contenido. */
  body: number;
  end: number;
}

const be = (b: Uint8Array, at: number, size: number): number => {
  let n = 0;
  for (let i = 0; i < size; i += 1) n = n * 256 + b[at + i];
  return n;
};

const damaged = () => new ToolError("CORRUPT_FILE", "HEIF");

export function isHeif(b: Uint8Array): "heic" | "avif" | null {
  if (b.length < 16 || latin1(b.subarray(4, 8)) !== "ftyp") return null;
  const brands = latin1(b.subarray(8, Math.min(b.length, be(b, 0, 4))));
  if (/avi[fs]/.test(brands)) return "avif";
  return /hei[cxms]|he[iv]c|hevx|mif1|msf1/.test(brands) ? "heic" : null;
}

/** La caja que empieza en `o`, o null si ahí no hay una bien formada. */
function boxAt(b: Uint8Array, o: number, to: number): Box | null {
  if (o + 8 > to) return null;
  let size = be(b, o, 4);
  let body = o + 8;
  if (size === 1 && o + 16 <= to) {
    size = be(b, o + 8, 8);
    body = o + 16;
  } else if (size === 0) size = to - o; // hasta el final
  if (size < body - o || o + size > to) return null;
  return { type: latin1(b.subarray(o + 4, o + 8)), start: o, body, end: o + size };
}

function boxes(b: Uint8Array, from: number, to: number): Box[] {
  const out: Box[] = [];
  for (let o = from; o + 8 <= to;) {
    const box = boxAt(b, o, to);
    if (!box) throw damaged();
    out.push(box);
    o = box.end;
  }
  return out;
}

/** Las cajas del archivo. Si tras la imagen hay algo que no lo es (hay móviles que añaden lo suyo), cuenta como una más. */
function topBoxes(b: Uint8Array): Box[] {
  const out: Box[] = [];
  for (let o = 0; o < b.length;) {
    const box = boxAt(b, o, b.length) ?? { type: "", start: o, body: o, end: b.length };
    if (!box.type && !out.some(({ type }) => type === "mdat" || type === "idat")) throw damaged();
    out.push(box);
    o = box.end;
  }
  return out;
}

/** Los elementos con metadatos (`iinf`): su número y si es EXIF o XMP. */
function metadataItems(b: Uint8Array, iinf: Box): Map<number, "exif" | "xmp" | "other"> {
  const items = new Map<number, "exif" | "xmp" | "other">();
  for (const box of boxes(b, iinf.body + (b[iinf.body] === 0 ? 6 : 8), iinf.end)) {
    const version = b[box.body];
    if (box.type !== "infe" || version < 2) continue;
    const wide = version === 2 ? 2 : 4;
    const id = be(b, box.body + 4, wide);
    const at = box.body + 4 + wide + 2;
    const type = latin1(b.subarray(at, at + 4));
    if (type === "Exif") items.set(id, "exif");
    else if (type === "mime" || type === "uri ") {
      const rest = latin1(b.subarray(at + 4, box.end));
      items.set(id, /rdf|xml|xap/i.test(rest) ? "xmp" : "other");
    }
  }
  return items;
}

/** Dónde está cada elemento: los trozos del archivo que ocupa (`iloc`), o null si no se puede saber. */
function places(b: Uint8Array, iloc: Box, idat: Box | undefined): Map<number, [number, number][] | null> {
  const version = b[iloc.body];
  const [offsetSize, lengthSize] = [b[iloc.body + 4] >> 4, b[iloc.body + 4] & 15];
  const [baseSize, indexSize] = [b[iloc.body + 5] >> 4, version ? b[iloc.body + 5] & 15 : 0];
  const wide = version < 2 ? 2 : 4;
  let o = iloc.body + 6;
  const read = (size: number) => {
    if (o + size > iloc.end) throw damaged();
    o += size;
    return be(b, o - size, size);
  };
  const out = new Map<number, [number, number][] | null>();
  for (let left = read(wide); left > 0; left -= 1) {
    const id = read(wide);
    const method = version ? read(2) & 15 : 0;
    const elsewhere = read(2) !== 0 || method > 1 || (method === 1 && !idat) || lengthSize === 0;
    const base = read(baseSize) + (method === 1 && idat ? idat.body : 0);
    const extents: [number, number][] = [];
    for (let n = read(2); n > 0; n -= 1) {
      read(indexSize);
      const start = base + read(offsetSize);
      const end = Math.min(b.length, start + read(lengthSize));
      if (start < end) extents.push([start, end]);
    }
    out.set(id, elsewhere ? null : extents);
  }
  return out;
}

/** Lo que tiene que estar en un HEIF para verlo; lo demás (vídeo de una foto en movimiento, firmas C2PA, XMP suelto) sobra. */
const NEEDED = new Set(["ftyp", "styp", "sidx", "meta", "mdat", "moov", "moof", "mfra", "pdin"]);
const C2PA_UUID = "\xd8\xfe\xc3\xd6\x1b\x0e\x48\x3c\x92\x97\x58\x28\x87\x7e\xc4\x81";

/** Vacía una caja sin cambiar lo que ocupa: `free` es la que los programas se saltan. */
function empty(b: Uint8Array, box: Box): void {
  b.set(latin1Bytes("free"), box.start + 4);
  b.fill(0, box.body, box.end);
}

/** Borra los datos del vídeo (`udta` y `meta` dentro de `moov`): lugar, móvil y fecha, también en las ráfagas. */
function emptyTrackData(b: Uint8Array, box: Box, clean: (inner: Box) => void): void {
  for (const inner of boxes(b, box.body, box.end)) {
    if (["udta", "meta", "mvhd", "tkhd", "mdhd"].includes(inner.type)) clean(inner);
    else if (inner.type === "trak" || inner.type === "mdia") emptyTrackData(b, inner, clean);
  }
}

/** Propiedades con texto o fechas de alguien: descripción y etiquetas, texto alternativo, creación y modificación. */
const PERSONAL = new Set(["udes", "altt", "crtt", "mdft"]);

function emptyProperties(b: Uint8Array, inside: Box[], report: MetadataReport): void {
  const iprp = inside.find((box) => box.type === "iprp");
  const ipco = iprp && boxes(b, iprp.body, iprp.end).find((box) => box.type === "ipco");
  for (const box of ipco ? boxes(b, ipco.body, ipco.end) : []) {
    // Tras los 4 bytes de versión van textos acabados en cero o la fecha: en blanco siguen siendo válidos.
    if (!PERSONAL.has(box.type) || !b.subarray(box.body + 4, box.end).some((v) => v !== 0)) continue;
    b.fill(0, box.body + 4, box.end);
    report.other = true;
  }
}

const has = (b: Uint8Array, box: Box, pattern: RegExp) => pattern.test(latin1(b.subarray(box.body, box.end)));
const PLACE = /gps|\xa9xyz|loci|location/i;

export function cleanHeif(
  source: Uint8Array,
  mode: MetadataMode,
  keepOrientation: boolean,
  report: MetadataReport,
): Uint8Array {
  const b = source.slice();
  const top = topBoxes(b);
  const meta = top.find((box) => box.type === "meta");
  if (meta) {
    const inside = boxes(b, meta.body + 4, meta.end);
    const [iinf, iloc, idat] = ["iinf", "iloc", "idat"].map((type) => inside.find((box) => box.type === type));
    const where = iloc && places(b, iloc, idat);
    if (mode === "todo") emptyProperties(b, inside, report);
    for (const [id, kind] of iinf ? metadataItems(b, iinf) : []) {
      const extents = where?.get(id);
      if (!extents) throw damaged(); // hay datos y no se sabe dónde: no se puede decir que ha quedado limpia
      const data = new Uint8Array(extents.reduce((n, [from, to]) => n + to - from, 0));
      let o = 0;
      for (const [from, to] of extents) {
        data.set(b.subarray(from, to), o);
        o += to - from;
      }
      if (!data.some((v) => v !== 0)) continue;
      const cleaned = cleanItem(data, kind, mode, keepOrientation, report);
      o = 0;
      for (const [from, to] of extents) {
        b.set(cleaned.subarray(o, o + to - from), from);
        o += to - from;
      }
    }
  }
  // Lo de fuera de la imagen.
  let keep = b.length;
  for (const box of top.toReversed()) {
    const trackData = (inner: Box) => {
      if (inner.type.endsWith("hd")) {
        // Cuándo se grabó y cuándo se cambió, tras la versión: 4 bytes cada fecha, u 8 en la versión 1.
        if (mode === "todo")
          b.fill(0, inner.body + 4, Math.min(inner.end, inner.body + (b[inner.body] === 1 ? 20 : 12)));
        return;
      }
      if (inner.type === "meta" && !has(b, inner, /keys|ilst|xyz|gps/i)) return;
      if (has(b, inner, PLACE)) report.gps = true;
      else if (mode === "solo_gps") return;
      report.other ||= mode === "todo";
      empty(b, inner);
    };
    if (box.type === "moov") emptyTrackData(b, box, trackData);
    if (NEEDED.has(box.type) || !b.subarray(box.body, box.end).some((v) => v !== 0)) continue;
    const located = has(b, box, PLACE);
    if (mode === "solo_gps" && !located) continue;
    if (located && box.type !== "free") report.gps = true;
    if (box.type === "uuid" && latin1(b.subarray(box.body, box.body + 16)) === C2PA_UUID) report.credentials = true;
    else if (box.type === "mpvd") report.trailer = true;
    else if (box.type !== "free" && box.type !== "skip") report.other = true;
    if (box.end === keep) keep = box.start;
    else empty(b, box);
  }
  return b.subarray(0, keep);
}

function cleanItem(
  data: Uint8Array,
  kind: "exif" | "xmp" | "other",
  mode: MetadataMode,
  keepOrientation: boolean,
  report: MetadataReport,
): Uint8Array {
  if (kind === "exif") {
    // El principio dice dónde empieza el TIFF, pero hay programas que lo escriben mal: se busca.
    const start = latin1(data.subarray(0, 64)).search(/II\*\0|MM\0\*/);
    const tiff = start < 0 ? null : data.slice(start);
    const gps = tiff !== null && scrubGps(tiff, 0, tiff.length);
    if (mode === "solo_gps") {
      report.exif = true;
      report.gps ||= gps || !tiff;
      const out = data.slice();
      if (tiff) out.set(tiff, start);
      else out.fill(0); // no se entiende: mejor sin nada que decir que no llevaba el lugar
      return out;
    }
    const orientation = tiff ? (exifOrientation(tiff) ?? 1) : 1;
    const turned = keepOrientation && orientation > 1 && orientation <= 8;
    const minimal = orientationOnlyExif(turned ? orientation : 1);
    const out = new Uint8Array(data.length);
    if (out.length >= minimal.length + 4) out.set(minimal, 4);
    if (out.every((v, i) => v === data[i])) return data; // ya estaba limpia
    report.exif = true;
    report.gps ||= gps;
    report.orientationKept ||= turned;
    return out;
  }
  const text = latin1(data);
  if (kind === "other") {
    if (mode === "solo_gps" && !PLACE.test(text)) return data;
    report.other = true;
    return new Uint8Array(data.length);
  }
  const empty = '<x:xmpmeta xmlns:x="adobe:ns:meta/"/>';
  const nothing = (data.length >= empty.length ? empty : "").padEnd(data.length);
  if (text === nothing) return data;
  report.xmp = true;
  const { text: blanked, found } = blankXmpGps(text);
  const unreadable = !text.includes("<"); // comprimido: no se puede mirar dentro
  report.gps ||= found || (unreadable && mode === "solo_gps");
  return latin1Bytes(mode === "solo_gps" && !unreadable ? blanked : nothing);
}
