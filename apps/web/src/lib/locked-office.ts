// Los DOCX, XLSX y PPTX con contraseña de apertura (D-480): Office los cifra enteros y los guarda en un OLE2, así que por
// fuera no parecen lo que son. Lo mismo que `office_locked` de core/filetype.py, mirando solo la cabecera: el servidor ya ha
// dicho que hay uno protegido y aquí solo hace falta saber cuáles se llevan a «Quitar contraseña a Word, Excel y PowerPoint».
import { extOfName } from "@conversor/client-tools/filetype";

export const OFFICE_LOCKABLE = ["docx", "xlsx", "pptx"];
const OLE2 = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1];

export async function lockedOfficeFiles(files: File[]): Promise<File[]> {
  const locked = await Promise.all(
    files.map(async (file) => {
      if (!OFFICE_LOCKABLE.includes(extOfName(file.name))) return false;
      const head = new Uint8Array(
        await file
          .slice(0, OLE2.length)
          .arrayBuffer()
          .catch(() => new ArrayBuffer(0)),
      );
      return OLE2.every((byte, i) => head[i] === byte);
    }),
  );
  return files.filter((_, i) => locked[i]);
}
