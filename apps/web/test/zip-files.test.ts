import { describe, expect, it } from "vitest";

import { addPicked, fromDrop, fromInput, isSystemFile, suggestedName, zipFileName } from "@/lib/zip-files";

const file = (name: string, path = "", bytes = "x", lastModified = 1) =>
  Object.assign(new File([bytes], name, { lastModified }), path ? { webkitRelativePath: path } : {});

/** Una carpeta como las que da el navegador al soltarla: sus archivos llegan en tandas. */
type Tree = { [name: string]: Tree | string };
function entry(name: string, value: Tree | string): FileSystemEntry {
  if (typeof value === "string")
    return {
      isFile: true,
      name,
      file: (ok: (f: File) => void, no: () => void) => (value === "roto" ? no() : ok(file(name))),
    } as never;
  const children = Object.entries(value).map(([n, v]) => entry(n, v));
  return {
    isFile: false,
    isDirectory: true,
    name,
    createReader: () => {
      let at = 0;
      return { readEntries: (ok: (e: FileSystemEntry[]) => void) => ok(children.slice(at, (at += 2))) };
    },
  } as never;
}
const dropped = (items: [FileSystemEntry | null, File | null][]) =>
  ({
    items: items.map(([e, f]) => ({ kind: "file", webkitGetAsEntry: () => e, getAsFile: () => f })),
  }) as unknown as DataTransfer;

describe("archivos de crear-zip", () => {
  it("de una carpeta elegida o soltada, con su ruta, por muchos que tenga", async () => {
    expect(fromInput([file("a.txt"), file("b.txt", "viaje/b.txt")]).map((p) => p.path)).toEqual([
      "a.txt",
      "viaje/b.txt",
    ]);
    const many = Object.fromEntries(Array.from({ length: 7 }, (_, i) => [`${i}.jpg`, ""]));
    const got = await fromDrop(
      dropped([
        [entry("viaje", { ...many, dentro: { "x.txt": "", vacía: {} }, "y.txt": "roto" }), file("viaje")],
        [entry("z.txt", "roto"), file("z.txt")],
        // Una imagen arrastrada de otra página no tiene entrada: vale el archivo.
        [null, file("web.png")],
      ]),
    );
    expect(got.map((p) => p.path)).toEqual([
      ...Object.keys(many).map((n) => `viaje/${n}`),
      "viaje/dentro/x.txt",
      "z.txt",
      "web.png",
    ]);
  });
  it("no se repite el mismo archivo y lo oculto del sistema no entra", () => {
    const first = addPicked([], fromInput([file("a.txt"), file(".DS_Store"), file("Thumbs.db", "v/Thumbs.db")]));
    expect([first.files.length, first.hidden]).toEqual([1, 2]);
    expect(addPicked(first.files, fromInput([file("a.txt"), file("a.txt", "", "otro")])).files).toHaveLength(2);
    for (const p of [".DS_Store", "a/.DS_Store", "__MACOSX/a/b", "a/._foto.jpg", "desktop.ini"])
      expect(isSystemFile(p), p).toBe(true);
    for (const p of ["a/.env", "thumbs.db.txt", ".gitignore", "a_/b"]) expect(isSystemFile(p), p).toBe(false);
  });
  it("el nombre: el de la carpeta, el del único archivo o el de siempre, y sin lo que Windows no admite", () => {
    expect(suggestedName(fromInput([file("a", "viaje/a"), file("b", "viaje/x/b")]), "archivos")).toBe("viaje");
    expect(suggestedName(fromInput([file("cuentas.2026.xlsx")]), "archivos")).toBe("cuentas.2026");
    expect(suggestedName(fromInput([file(".env")]), "archivos")).toBe(".env");
    expect(suggestedName(fromInput([file("a", "v/a"), file("b")]), "archivos")).toBe("archivos");
    expect(zipFileName("Fotos: verano/2026?.ZIP", "archivos")).toBe("Fotos- verano-2026-.zip");
    expect(zipFileName("  ..", "archivos")).toBe("archivos.zip");
    expect(zipFileName("año.zip", "archivos")).toBe("año.zip");
  });
});
