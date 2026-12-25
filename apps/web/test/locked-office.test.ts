// D-480: qué archivos se llevan a «Quitar contraseña a Word, Excel y PowerPoint».
import { describe, expect, it } from "vitest";

import { lockedOfficeFiles } from "../src/lib/locked-office";

const OLE = [0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1, 0, 0];
const file = (name: string, bytes: number[]) => new File([new Uint8Array(bytes)], name);

describe("lockedOfficeFiles", () => {
  it("solo los de Office de ahora que por dentro son un OLE2", async () => {
    const files = [
      file("abierto.docx", [0x50, 0x4b, 3, 4]),
      file("Cerrado.DOCX", OLE),
      file("viejo.doc", OLE),
      file("cuentas.xlsx", OLE),
      file("vacío.pptx", []),
      file("carta.pdf", OLE),
    ];
    expect((await lockedOfficeFiles(files)).map((f) => f.name)).toEqual(["Cerrado.DOCX", "cuentas.xlsx"]);
  });
});
