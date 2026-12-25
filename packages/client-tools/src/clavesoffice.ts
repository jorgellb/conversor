// desbloquear-office y proteger-office (D-467 y D-468): la contraseña de Word, PowerPoint y Excel se quita o se pone en el
// navegador, así que ni el documento ni la contraseña salen del equipo. Quitar la de apertura exige saberla; la que solo impide
// editar (una hoja de Excel, un formulario de Word) no cifra nada y basta con borrarla.
import {
  ToolError,
  derivedName,
  extOf,
  withBatchZip,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { notesFor, type Locale, type OfficeUnlock } from "./notes";
import { encryptOffice } from "./officecrypto";
import { OFFICE_MIME, openPackage, pack, unlockOffice } from "./officepackage";
import { isCfb } from "./cfb";

export interface ProtegerOfficeOptions {
  contrasena?: string | null;
}

const encoder = new TextEncoder();
const LT = 0x3c;
const GT = 0x3e;
const SLASH = 0x2f;
/** Letras, números y lo que puede llevar el prefijo de una etiqueta («x:sheetProtection»). */
const inName = (c: number) =>
  (c >= 0x61 && c <= 0x7a) || (c >= 0x41 && c <= 0x5a) || (c >= 0x2d && c <= 0x3a) || c === 0x5f;

function indexOf(bytes: Uint8Array, what: Uint8Array, from: number): number {
  for (let i = bytes.indexOf(what[0], from); i >= 0; i = bytes.indexOf(what[0], i + 1)) {
    let k = 1;
    while (k < what.length && bytes[i + k] === what[k]) k += 1;
    if (k === what.length) return i;
  }
  return -1;
}

/** Sin esas etiquetas, buscadas en los bytes: una hoja puede ocupar cientos de megas y pasarla a texto no cabe. */
export function withoutTag(bytes: Uint8Array, tag: string): Uint8Array {
  const name = encoder.encode(tag);
  const cuts: [from: number, to: number][] = [];
  for (let i = indexOf(bytes, name, 0); i >= 0; i = indexOf(bytes, name, i + name.length)) {
    let from = i - 1;
    while (from > 0 && i - from < 32 && inName(bytes[from]) && bytes[from] !== SLASH) from -= 1;
    const after = bytes[i + name.length];
    if (bytes[from] !== LT || (inName(after) && after !== SLASH)) continue;
    let to = bytes.indexOf(GT, i);
    if (to < 0) break;
    if (bytes[to - 1] !== SLASH) {
      // Con cierre aparte: hasta el final del cierre.
      const close = indexOf(bytes, name, to);
      to = close < 0 ? to : bytes.indexOf(GT, close);
    }
    cuts.push([from, to + 1]);
  }
  if (!cuts.length) return bytes;
  const out = new Uint8Array(bytes.length - cuts.reduce((n, [a, b]) => n + b - a, 0));
  let [at, read] = [0, 0];
  for (const [a, b] of [...cuts, [bytes.length, bytes.length]]) {
    out.set(bytes.subarray(read, a), at);
    at += a - read;
    read = b;
  }
  return out;
}

/** Dónde se guarda cada protección que no cifra. */
const LOCKS: { path: RegExp; tag: string; what: Exclude<keyof OfficeUnlock, "opened"> }[] = [
  { path: /^xl\/(?:worksheets|chartsheets|dialogsheets)\/[^/]+\.xml$/i, tag: "sheetProtection", what: "sheets" },
  { path: /^xl\/workbook\.xml$/i, tag: "workbookProtection", what: "structure" },
  { path: /^xl\/workbook\.xml$/i, tag: "fileSharing", what: "saving" },
  { path: /^word\/settings\.xml$/i, tag: "documentProtection", what: "editing" },
  { path: /^word\/settings\.xml$/i, tag: "writeProtection", what: "saving" },
  { path: /^ppt\/presentation\.xml$/i, tag: "modifyVerifier", what: "saving" },
];

const named = (file: InFile, suffix: string) => {
  const ext = OFFICE_MIME[extOf(file.name)] ? extOf(file.name) : "docx";
  return { name: derivedName(file.name, suffix, ext), mime: OFFICE_MIME[ext] };
};

export async function desbloquearOffice(
  files: InFile[],
  passwords?: Record<string, string>,
  progress?: Progress,
  locale: Locale = "es",
): Promise<ToolResult> {
  const t = notesFor(locale);
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  const signed: string[] = [];
  for (const [i, file] of files.entries()) {
    const { open, password } = unlockOffice(file, passwords);
    const doc = openPackage(open);
    const done: OfficeUnlock = { opened: password !== undefined, sheets: 0, structure: 0, saving: 0, editing: 0 };
    for (const path of Object.keys(doc.files))
      for (const lock of LOCKS) {
        if (!lock.path.test(path)) continue;
        const free = withoutTag(doc.files[path], lock.tag);
        if (free === doc.files[path]) continue;
        doc.files[path] = free;
        done[lock.what] += 1;
      }
    const changed = done.sheets + done.structure + done.saving + done.editing > 0;
    outputs.push({ ...named(file, "-desbloqueado"), bytes: changed ? pack(doc) : open.bytes });
    notes.push(t.officeUnlocked(file.name, done));
    if (changed && Object.keys(doc.files).some((name) => /^_xmlsignatures\/.*\.xml$/i.test(name)))
      signed.push(file.name);
    progress?.((i + 1) / files.length);
  }
  if (signed.length) notes.push(t.signatureLost(signed));
  return { outputs: withBatchZip(outputs, "documentos-desbloqueados.zip"), notes };
}

export async function protegerOffice(
  files: InFile[],
  o: ProtegerOfficeOptions,
  progress?: Progress,
  locale: Locale = "es",
): Promise<ToolResult> {
  if (!o.contrasena) throw new ToolError("INVALID_OPTIONS", "protect_empty");
  const outputs: OutFile[] = [];
  for (const [i, file] of files.entries()) {
    if (isCfb(file.bytes)) {
      // Con contraseña ya puesta, o de un Office antiguo: se dice cuál de las dos cosas es.
      try {
        unlockOffice(file);
      } catch (err) {
        if (err instanceof ToolError && err.code === "PASSWORD_REQUIRED")
          throw new ToolError("INVALID_OPTIONS", `protect_twice:${file.name}`);
        throw err;
      }
    }
    openPackage(file);
    outputs.push({ ...named(file, "-protegido"), bytes: encryptOffice(file.bytes, o.contrasena) });
    progress?.((i + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "documentos-protegidos.zip"), notes: [notesFor(locale).officeProtected] };
}
