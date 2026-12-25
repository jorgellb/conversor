// Lo común de los documentos de Office y LibreOffice: abrirlos, con su contraseña si la tienen, y volver a guardarlos.
import { unzipSync, zipSync, type Zippable } from "fflate";

import { isCfb } from "./cfb";
import { ToolError, type InFile } from "./common";
import { decryptOffice, officeStreams } from "./officecrypto";

export const OFFICE_MIME: Record<string, string> = {
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  odt: "application/vnd.oasis.opendocument.text",
  odp: "application/vnd.oasis.opendocument.presentation",
  ods: "application/vnd.oasis.opendocument.spreadsheet",
};

/** Lo que puede ocupar un documento abierto: más no cabe en una pestaña, y es lo que hace una bomba ZIP. */
const MAX_INFLATED = 1024 ** 3;
const PACKED = /\.(jpe?g|png|gif|webp|tiff?|mp4|m4[av]|mov|wmv|avi|mp3|wma|zip|docx|xlsx|pptx|bin|wdp|emz|wmz)$/i;

const decoder = new TextDecoder();

/** Con ella cifra Office lo que solo tiene protegida la edición: lo abre todo el mundo sin que se pida nada. */
const EVERYONE = "VelvetSweatshop";

/**
 * El documento abierto con su contraseña, si la tiene, y cuál era. Se prueban las que ya se han escrito para otros archivos: es
 * normal que una carpeta entera lleve la misma. Si no vale ninguna, la página la pide (PASSWORD_REQUIRED).
 */
export function unlockOffice(
  file: InFile,
  passwords: Record<string, string> = {},
): { open: InFile; password?: string } {
  if (!isCfb(file.bytes)) return { open: file };
  const own = passwords[file.name];
  try {
    const locked = officeStreams(file.bytes);
    if (!locked) throw new ToolError("UNSUPPORTED_FORMAT", "office_old");
    for (const password of own === undefined ? new Set([EVERYONE, ...Object.values(passwords)]) : [own]) {
      const bytes = decryptOffice(locked, password);
      if (bytes) return { open: { name: file.name, bytes }, password };
    }
  } catch (err) {
    throw err instanceof ToolError ? new ToolError(err.code, `${err.message}:${file.name}`) : err;
  }
  throw new ToolError(own === undefined ? "PASSWORD_REQUIRED" : "WRONG_PASSWORD", file.name);
}

export interface Package {
  files: Record<string, Uint8Array>;
  /** Lo que ocupaba cada parte dentro del archivo, ya comprimida. */
  packed: Map<string, number>;
  /** El nombre de cada parte por su nombre en minúsculas: en Office da igual cómo se escriba. */
  names: Map<string, string>;
  odf: boolean;
}

export function openPackage(file: InFile): Package {
  const packed = new Map<string, number>();
  let total = 0;
  let files: Record<string, Uint8Array>;
  try {
    files = unzipSync(file.bytes, {
      filter: (f) => {
        total += f.originalSize;
        if (total > MAX_INFLATED) throw new ToolError("LIMIT_EXCEEDED", `office_big:${file.name}`);
        packed.set(f.name, f.size);
        return true;
      },
    });
  } catch (err) {
    if (err instanceof ToolError) throw err;
    throw new ToolError("CORRUPT_FILE", `file_damaged:${file.name}`);
  }
  const odf = Boolean(files.mimetype && files["META-INF/manifest.xml"]);
  if (!odf && !files["[Content_Types].xml"]) throw new ToolError("CORRUPT_FILE", `file_damaged:${file.name}`);
  if (odf && decoder.decode(files["META-INF/manifest.xml"]).includes("encryption-data"))
    throw new ToolError("UNSUPPORTED_FORMAT", `office_locked:${file.name}`);
  const names = new Map(Object.keys(files).map((name) => [name.toLowerCase(), name]));
  return { files, packed, names, odf };
}

export function pack({ files, odf }: Package): Uint8Array {
  const tree: Zippable = {};
  const mtime = new Date(1980, 0, 1);
  // En los de LibreOffice, «mimetype» va el primero y sin comprimir: así se reconoce el archivo.
  const names = Object.keys(files);
  if (odf) names.sort((a, b) => Number(b === "mimetype") - Number(a === "mimetype"));
  for (const name of names) {
    const data = files[name];
    const level = name === "mimetype" || !data.length || PACKED.test(name) ? 0 : data.length > 20 * 1024 * 1024 ? 6 : 9;
    tree[name] = [data, { level, mtime }];
  }
  return zipSync(tree);
}
