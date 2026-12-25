// Los archivos de crear-zip (D-470), con la carpeta de la que salen: del selector, del de carpetas o de lo que se suelta.
import type { ZipSource } from "@conversor/client-tools/zip";

export type Picked = { path: string; file: File };

const SYSTEM = /^(\.DS_Store|\._.*|Thumbs\.db|ehthumbs\.db|desktop\.ini|\.Spotlight-V100|\.Trashes)$/i;
/** Lo que el sistema deja en cada carpeta sin enseñarlo: en el ZIP solo estorba. */
export const isSystemFile = (path: string) => path.split("/").some((part) => SYSTEM.test(part) || part === "__MACOSX");

/** Del selector: con «Elegir carpeta», el navegador dice la ruta de cada uno. */
export const fromInput = (files: Iterable<File>): Picked[] =>
  Array.from(files, (file) => ({ path: file.webkitRelativePath || file.name, file }));

async function walk(entry: FileSystemEntry, path: string): Promise<Picked[]> {
  if (entry.isFile) {
    const file = await new Promise<File | null>((resolve) =>
      (entry as FileSystemFileEntry).file(resolve, () => resolve(null)),
    );
    return file ? [{ path: path + entry.name, file }] : [];
  }
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  const found: Picked[] = [];
  // De cien en cien: hay que pedir hasta que no quede ninguno.
  for (;;) {
    const batch = await new Promise<FileSystemEntry[]>((resolve) => reader.readEntries(resolve, () => resolve([])));
    if (!batch.length) return found;
    for (const child of batch) found.push(...(await walk(child, `${path}${entry.name}/`)));
  }
}

/** De lo que se suelta, con lo que haya dentro de las carpetas. Hay que llamarla en el propio aviso: después se vacía. */
export function fromDrop(data: DataTransfer): Promise<Picked[]> {
  const lists = Array.from(data.items ?? [])
    .filter((i) => i.kind === "file")
    .map((item) => {
      // Un archivo suelto ya viene entero; y uno que no sale del disco (una imagen de otra página) no tiene entrada.
      const entry = item.webkitGetAsEntry?.();
      const file = item.getAsFile();
      return entry?.isDirectory ? walk(entry, "") : file ? fromInput([file]) : [];
    });
  return Promise.all(lists).then((all) => all.flat());
}

/** Los que se guardan, sin repetir el mismo dos veces, y cuántos ocultos del sistema se dejan fuera. */
export function addPicked(current: Picked[], incoming: Picked[]): { files: Picked[]; hidden: number } {
  const wanted = incoming.filter((p) => !isSystemFile(p.path));
  const key = (p: Picked) => `${p.path}\n${p.file.size}\n${p.file.lastModified}`;
  const seen = new Set(current.map(key));
  return { files: [...current, ...wanted.filter((p) => !seen.has(key(p)))], hidden: incoming.length - wanted.length };
}

/** El nombre que tendría sentido: el de la carpeta o el del único archivo. */
export function suggestedName(files: Picked[], fallback: string): string {
  const tops = new Set(files.map((f) => (f.path.includes("/") ? f.path.slice(0, f.path.indexOf("/")) : "")));
  const [top] = tops;
  if (tops.size === 1 && top) return top;
  if (files.length !== 1) return fallback;
  const { name } = files[0].file;
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(0, dot) : name;
}

/** Lo escrito, sin lo que Windows no admite en un nombre y con su extensión una sola vez. */
export function zipFileName(name: string, fallback: string): string {
  const clean = name
    .replace(/\.zip$/i, "")
    .replace(/[\\/:*?"<>|\u0000-\u001f]/g, "-")
    .replace(/^[\s.]+|[\s.]+$/g, "");
  return `${clean || fallback}.zip`;
}

export const toSources = (files: Picked[]): ZipSource[] => files.map(({ path, file }) => ({ path, file }));
