// Tipos y utilidades compartidas por las herramientas de navegador (A.0).
import { zipSync, type Zippable } from "fflate";
import {
  EncryptedPDFError,
  PDFArray,
  PDFBool,
  PDFCrossRefStream,
  PDFDict,
  PDFDocument,
  PDFInvalidObject,
  PDFName,
  PDFNumber,
  PDFRef,
  PDFStream,
  rgb,
  type PDFObject,
  type RGB,
} from "@cantoo/pdf-lib";

export interface InFile {
  name: string;
  bytes: Uint8Array;
}

export interface OutFile {
  name: string;
  bytes: Uint8Array;
  mime: string;
  note?: string;
}

export interface ToolResult {
  outputs: OutFile[];
  notes: string[];
  /** Texto que se muestra en pantalla en vez de descargarse (p. ej. contraseñas generadas). */
  display?: string[];
  /** Datos para la página (p. ej. los campos de firma que hacer-pdf-rellenable pide al servidor). */
  data?: Record<string, unknown>;
}

export type Progress = (fraction: number) => void;

import { ToolError } from "./tool-error";

export { ToolError };

/**
 * pdf-lib se detiene cada 100 objetos al leer y cada 50 al guardar para no congelar la página, y cada pausa son 4 ms en el
 * navegador: con 77 000 objetos, nueve segundos parado. En un worker no hay página que congelar (D-435).
 */
export const OBJECTS_PER_TICK = typeof document === "undefined" ? Infinity : 2_000;
export const SAVE_OPTIONS = { useObjectStreams: true, objectsPerTick: OBJECTS_PER_TICK };

interface CrossRefEntries {
  entries: { ref: PDFRef }[];
}

/**
 * Al guardar, pdf-lib buscaba el sitio de cada objeto recorriendo la tabla desde el principio: con 77 000 objetos (un libro de
 * instrucciones de Hacienda) cualquier herramienta tardaba medio minuto en escribir el PDF. Se busca por mitades, y casi siempre
 * va al final (D-435).
 */
Object.assign(PDFCrossRefStream.prototype, {
  appendEntry(this: CrossRefEntries, entry: { ref: PDFRef }) {
    const { entries } = this;
    let [low, high] = [0, entries.length];
    if (high && entries[high - 1].ref.objectNumber <= entry.ref.objectNumber) low = high;
    while (low < high) {
      const middle = (low + high) >> 1;
      if (entries[middle].ref.objectNumber > entry.ref.objectNumber) high = middle;
      else low = middle + 1;
    }
    entries.splice(low, 0, entry);
  },
});

export const MM_TO_PT = 72 / 25.4;

export const PAPER_MM: Record<string, [number, number]> = {
  A0: [841, 1189],
  A1: [594, 841],
  A2: [420, 594],
  A3: [297, 420],
  A4: [210, 297],
  A5: [148, 210],
  A6: [105, 148],
  Letter: [215.9, 279.4],
  Legal: [215.9, 355.6],
};

export const MIME: Record<string, string> = {
  pdf: "application/pdf",
  zip: "application/zip",
  jpg: "image/jpeg",
  png: "image/png",
  webp: "image/webp",
  gif: "image/gif",
  txt: "text/plain",
};

/** Caracteres de control y los que Windows no admite en un nombre (dentro de un ZIP nadie los cambia al descargar). */
const UNSAFE_NAME = /[\u0000-\u001f\u007f<>:"|?*]/g;
/**
 * Bytes (en UTF-8) del nombre sin la extensión: con el sufijo («-p12», «-folleto») y la extensión cabe en los 255 bytes
 * que admiten los sistemas de archivos para un nombre.
 */
const MAX_STEM_BYTES = 200;

const utf8Length = (char: string) => {
  const cp = char.codePointAt(0)!;
  return cp < 0x80 ? 1 : cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4;
};

/**
 * Nombre sin carpeta ni extensión, listo para nombrar un resultado: sin caracteres que Windows no admite, sin espacios ni
 * puntos al final y con 200 bytes como mucho (sin partir un emoji por la mitad).
 */
export function stem(name: string): string {
  const base = name.split(/[\\/]/).pop() ?? name;
  const dot = base.lastIndexOf(".");
  const clean = (dot > 0 ? base.slice(0, dot) : base).replace(UNSAFE_NAME, "_").trim();
  let short = "";
  let bytes = 0;
  for (const char of clean) {
    bytes += utf8Length(char);
    if (bytes > MAX_STEM_BYTES) break;
    short += char;
  }
  return short.trimEnd().replace(/[. ]+$/, "") || "archivo";
}

export function extOf(name: string): string {
  const dot = name.lastIndexOf(".");
  const ext = dot >= 0 ? name.slice(dot + 1).toLowerCase() : "";
  return ext === "jpeg" ? "jpg" : ext === "tif" ? "tiff" : ext;
}

export function derivedName(original: string, suffix: string, ext: string): string {
  return `${stem(original)}${suffix}.${ext}`;
}

export function hexColor(hex: string): RGB {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) throw new ToolError("INVALID_OPTIONS", `Color no válido: ${hex}`);
  const n = parseInt(m[1], 16);
  return rgb(((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255);
}

/**
 * Tras descifrar, quita los flujos XRef antiguos: llevan /Encrypt y, si se vuelven a escribir, el archivo
 * se recarga como cifrado aunque ya no lo esté.
 */
function dropStaleXrefStreams(doc: PDFDocument): void {
  for (const [ref, obj] of doc.context.enumerateIndirectObjects()) {
    if (obj instanceof PDFInvalidObject) {
      // El XRef original no va cifrado, así que el parser que descifra no lo entiende y lo guarda en bruto.
      const raw = new TextDecoder("latin1").decode((obj as unknown as { data?: Uint8Array }).data ?? new Uint8Array());
      if (/\/XRef|\/Encrypt/.test(raw)) doc.context.delete(ref);
      continue;
    }
    const dict = obj instanceof PDFDict ? obj : (obj as { dict?: unknown }).dict;
    if (!(dict instanceof PDFDict)) continue;
    const type = dict.get(PDFName.of("Type"))?.toString();
    const looksLikeTrailer = dict.has(PDFName.of("Root")) && dict.has(PDFName.of("Size"));
    // Los ObjStm antiguos ya están extraídos: si se reescriben, al recargar pisarían los objetos editados.
    if (type === "/XRef" || type === "/ObjStm" || looksLikeTrailer) doc.context.delete(ref);
  }
}

/**
 * Un PDF sin páginas no sirve a ninguna herramienta: pdf-lib abre así un PDF cortado (reconstruye lo que encuentra y el
 * árbol de páginas apunta a objetos que no están) y después unir-pdf fallaba con «Algo ha fallado» y girar-pdf devolvía
 * un PDF vacío. El detalle lleva el nombre: con varios archivos, dice cuál.
 */
/**
 * Formulario XFA dinámico (D-410): sus páginas las compone Adobe Reader al abrirlo; dentro del PDF solo hay una que dice
 * «Please wait…», y es la que se convertía. La misma regla está en `tools/entradas.py` y en `openPdfFile`.
 */
function isDynamicXfa(doc: PDFDocument): boolean {
  if (doc.catalog.lookup(PDFName.of("NeedsRendering")) !== PDFBool.True || doc.getPageCount() !== 1) return false;
  return (doc.getPage(0).node.Annots()?.size() ?? 0) <= 1;
}

function withPages(doc: PDFDocument, file: InFile, opts: LoadOptions): PDFDocument {
  if (!doc.getPageCount()) throw new ToolError("CORRUPT_FILE", `pdf_no_pages:${file.name}`);
  if (!opts.dynamicXfa && isDynamicXfa(doc)) throw new ToolError("UNSUPPORTED_FORMAT", `xfa_dynamic:${file.name}`);
  return doc;
}

export interface LoadOptions {
  preserveXFA?: boolean;
  /** Para lo que no mira las páginas (los metadatos): abrir también un XFA dinámico. */
  dynamicXfa?: boolean;
}

/** Si los bytes llevan ese texto (ASCII) tal cual, y cuántas veces como mucho interesa contar. */
function countText(bytes: Uint8Array, text: string, limit = Infinity): number {
  const first = text.charCodeAt(0);
  let found = 0;
  for (let at = bytes.indexOf(first); at >= 0 && found < limit; at = bytes.indexOf(first, at + 1)) {
    let k = 1;
    while (k < text.length && bytes[at + k] === text.charCodeAt(k)) k += 1;
    if (k === text.length) found += 1;
  }
  return found;
}

/**
 * Cifrado con un certificado o con la licencia de otro programa: ninguna contraseña lo abre. El cifrado con contraseña se
 * llama siempre /Standard, y el diccionario que lo dice no se puede comprimir.
 */
export function foreignLock(bytes: Uint8Array): boolean {
  return countText(bytes, "/Encrypt", 1) > 0 && countText(bytes, "/Standard", 1) === 0;
}

/**
 * Si lleva alguna firma digital: /ByteRange, que dice qué bytes cubre, va siempre a la vista. La marca de Adobe que activa
 * funciones de Reader (/UR3) se guarda igual y no es una firma de nadie.
 */
export function isSigned(bytes: Uint8Array): boolean {
  return countText(bytes, "/ByteRange") > countText(bytes, "/UR3");
}

export async function loadPdf(file: InFile, password?: string, opts: LoadOptions = {}): Promise<PDFDocument> {
  let doc: PDFDocument;
  try {
    doc = await PDFDocument.load(file.bytes, {
      password,
      updateMetadata: false,
      preserveXFA: opts.preserveXFA,
      parseSpeed: OBJECTS_PER_TICK,
    });
    if (password) dropStaleXrefStreams(doc);
    // pdf-lib abre sin quejarse un PDF sin árbol de páginas y falla después, con un error suyo que llegaba como «Algo ha
    // fallado»: se recorre aquí para que sea «archivo dañado», con su salida a reparar-pdf.
    doc.getPageCount();
  } catch (err) {
    const text = String((err as Error)?.message);
    if (foreignLock(file.bytes)) throw new ToolError("UNSUPPORTED_FORMAT", `pdf_certificate:${file.name}`);
    if (!password && (err instanceof EncryptedPDFError || /encrypt|password/i.test(text))) {
      // Solo con contraseña de permisos se abre sin ninguna, como en cualquier lector (y como en el servidor, D-198).
      try {
        const opened = await PDFDocument.load(file.bytes, {
          parseSpeed: OBJECTS_PER_TICK,
          password: "",
          updateMetadata: false,
          preserveXFA: opts.preserveXFA,
        });
        dropStaleXrefStreams(opened);
        return withPages(opened, file, opts);
      } catch (inner) {
        if (inner instanceof ToolError) throw inner;
        throw new ToolError("PASSWORD_REQUIRED", file.name);
      }
    }
    if (err instanceof EncryptedPDFError || /encrypt|password/i.test(text)) {
      throw new ToolError(password ? "WRONG_PASSWORD" : "PASSWORD_REQUIRED", file.name);
    }
    throw new ToolError("CORRUPT_FILE", `pdf_damaged:${file.name}`);
  }
  return withPages(doc, file, opts);
}

/**
 * Quita el permiso de Adobe que activa funciones de Reader (/UR3, D-410): va firmado sobre el archivo original, así que
 * tras cualquier cambio Adobe Reader avisa de que «se ha modificado» y bloquea los campos. Lo llevan muchos impresos
 * oficiales. No es la firma de nadie.
 */
export function dropUsageRights(doc: PDFDocument): void {
  const perms = doc.catalog.lookupMaybe(PDFName.of("Perms"), PDFDict);
  const keys = ["UR3", "UR"].map((k) => PDFName.of(k)).filter((k) => perms?.has(k));
  if (!perms || !keys.length) return;
  for (const key of keys) perms.delete(key);
  if (!perms.keys().length) doc.catalog.delete(PDFName.of("Perms"));
  // El aviso de «solo se puede añadir al final» venía de ese permiso: sin firmas no tiene sentido.
  if (perms.keys().length) return;
  const form = doc.catalog.lookupMaybe(PDFName.of("AcroForm"), PDFDict);
  const flags = form?.lookup(PDFName.of("SigFlags"));
  if (flags instanceof PDFNumber && (flags.asNumber() & 1) === 0) form!.delete(PDFName.of("SigFlags"));
}

/**
 * Borra los objetos a los que ya no llega nada desde el catálogo: una página quitada, el contenido sustituido o los campos
 * escondidos de un formulario aplanado seguirían dentro del archivo aunque no se vean.
 */
export function pruneUnreachable(doc: PDFDocument): number {
  const ctx = doc.context;
  const seen = new Set<string>();
  const stack: (PDFObject | undefined)[] = [
    ctx.trailerInfo.Root,
    ctx.trailerInfo.Info,
    ctx.trailerInfo.Encrypt,
    ctx.trailerInfo.ID,
  ];
  while (stack.length) {
    const obj = stack.pop();
    if (!obj) continue;
    if (obj instanceof PDFRef) {
      if (seen.has(obj.tag)) continue;
      seen.add(obj.tag);
      stack.push(ctx.lookup(obj));
    } else if (obj instanceof PDFDict) {
      for (const [, value] of obj.entries()) stack.push(value);
    } else if (obj instanceof PDFArray) {
      for (const item of obj.asArray()) stack.push(item);
    } else if (obj instanceof PDFStream) {
      stack.push(obj.dict);
    } else if (obj instanceof PDFInvalidObject) {
      // Un objeto que la biblioteca no ha entendido se copia tal cual: lo que cite no se puede quitar.
      const raw = new Uint8Array(obj.sizeInBytes());
      obj.copyBytesInto(raw, 0);
      for (const m of new TextDecoder("latin1").decode(raw).matchAll(/(\d+)\s+(\d+)\s+R\b/g))
        stack.push(PDFRef.of(Number(m[1]), Number(m[2])));
    }
  }
  let removed = 0;
  for (const [ref] of ctx.enumerateIndirectObjects()) {
    if (!seen.has(ref.tag)) {
      ctx.delete(ref);
      removed += 1;
    }
  }
  return removed;
}

/** Guarda el PDF sin restos de lo que se ha quitado y sin tocar los campos que nadie ha cambiado. */
export async function savePdf(doc: PDFDocument): Promise<Uint8Array> {
  dropUsageRights(doc);
  await doc.flush(); // las letras y las imágenes incrustadas no existen como objetos hasta aquí
  pruneUnreachable(doc);
  return doc.save({ ...SAVE_OPTIONS, updateFieldAppearances: false });
}

export function pdfOut(name: string, bytes: Uint8Array, note?: string): OutFile {
  return { name, bytes, mime: MIME.pdf, note };
}

/** Un archivo por entrada más un ZIP con todo cuando hay más de uno (A.0). */
export function withBatchZip(outputs: OutFile[], zipName: string): OutFile[] {
  if (outputs.length <= 1) return outputs;
  return [...outputs, zipOutputs(outputs, zipName)];
}

/** Lo que ya va comprimido: en el ZIP apenas baja y con miles de PDF costaba más tiempo que hacerlos. */
const COMPRESSED = /\.(jpe?g|png|webp|gif|avif|zip|mp3|pdf|docx|xlsx|pptx|epub|od[tsp])$/i;

export function zipOutputs(outputs: OutFile[], zipName: string): OutFile {
  const used = new Set<string>();
  const tree: Zippable = {};
  for (const out of outputs) {
    let name = out.name;
    let n = 2;
    while (used.has(name)) {
      const dot = out.name.lastIndexOf(".");
      name = dot > 0 ? `${out.name.slice(0, dot)}-${n}${out.name.slice(dot)}` : `${out.name}-${n}`;
      n += 1;
    }
    used.add(name);
    const stored = COMPRESSED.test(name);
    tree[name] = [out.bytes, { level: stored ? 0 : 6 }];
  }
  return { name: zipName, bytes: zipSync(tree), mime: MIME.zip, note: "zip" };
}

/** Rejilla de 9 posiciones (A.0): devuelve la esquina inferior izquierda del cuadro de w × h. */
export function anchor(
  position: string,
  box: { x: number; y: number; width: number; height: number },
  w: number,
  h: number,
  marginX: number,
  marginY: number,
): { x: number; y: number } {
  const [row, col] = splitPosition(position);
  const x =
    col === "izquierda"
      ? box.x + marginX
      : col === "derecha"
        ? box.x + box.width - marginX - w
        : box.x + (box.width - w) / 2;
  const y =
    row === "arriba"
      ? box.y + box.height - marginY - h
      : row === "abajo"
        ? box.y + marginY
        : box.y + (box.height - h) / 2;
  return { x, y };
}

export function splitPosition(position: string): [string, string] {
  if (position === "centro") return ["medio", "centro"];
  const [row, col] = position.split("-");
  return [row ?? "medio", col ?? "centro"];
}

export function mirrorPosition(position: string): string {
  if (position.endsWith("-izquierda")) return position.replace("-izquierda", "-derecha");
  if (position.endsWith("-derecha")) return position.replace("-derecha", "-izquierda");
  return position;
}
