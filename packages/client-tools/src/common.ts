// Tipos y utilidades compartidas por las herramientas de navegador (A.0).
import { zipSync, type Zippable } from "fflate";
import { EncryptedPDFError, PDFDict, PDFDocument, PDFInvalidObject, PDFName, rgb, type RGB } from "@cantoo/pdf-lib";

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
function withPages(doc: PDFDocument, file: InFile): PDFDocument {
  if (!doc.getPageCount()) throw new ToolError("CORRUPT_FILE", `pdf_no_pages:${file.name}`);
  return doc;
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

export async function loadPdf(
  file: InFile,
  password?: string,
  opts: { preserveXFA?: boolean } = {},
): Promise<PDFDocument> {
  let doc: PDFDocument;
  try {
    doc = await PDFDocument.load(file.bytes, { password, updateMetadata: false, preserveXFA: opts.preserveXFA });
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
          password: "",
          updateMetadata: false,
          preserveXFA: opts.preserveXFA,
        });
        dropStaleXrefStreams(opened);
        return withPages(opened, file);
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
  return withPages(doc, file);
}

export async function savePdf(doc: PDFDocument): Promise<Uint8Array> {
  return doc.save({ useObjectStreams: true });
}

export function pdfOut(name: string, bytes: Uint8Array, note?: string): OutFile {
  return { name, bytes, mime: MIME.pdf, note };
}

/** Un archivo por entrada más un ZIP con todo cuando hay más de uno (A.0). */
export function withBatchZip(outputs: OutFile[], zipName: string): OutFile[] {
  if (outputs.length <= 1) return outputs;
  return [...outputs, zipOutputs(outputs, zipName)];
}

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
    const stored = /\.(jpg|jpeg|png|webp|zip|mp3)$/i.test(name);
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
