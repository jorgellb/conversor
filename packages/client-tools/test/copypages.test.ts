import { PDFDict, PDFDocument, PDFName, PDFRef, StandardFonts, degrees } from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { runClientTool } from "../src/index";
import { pageContent } from "../src/pdfutil";
import { contentText, hexOf, open } from "./helpers";

/** Índice en la página 1 con enlaces a las demás, y texto propio en cada una. */
async function linked(pages = 4): Promise<{ name: string; bytes: Uint8Array }> {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (let i = 1; i <= pages; i += 1)
    doc.addPage([300, 300]).drawText(`SECRETO ${i}`, { x: 20, y: 150, size: 12, font });
  const all = doc.getPages();
  for (const target of all.slice(1)) {
    all[0].node.addAnnot(
      doc.context.register(
        doc.context.obj({ Type: "Annot", Subtype: "Link", Rect: [0, 0, 10, 10], Dest: [target.ref, "Fit"] }),
      ),
    );
  }
  return { name: "indice.pdf", bytes: await doc.save() };
}

/** Todo el contenido descomprimido de los objetos del archivo, se vea en una página o no. */
async function everything(bytes: Uint8Array): Promise<string> {
  const doc = await open(bytes);
  let text = "";
  for (const [, obj] of doc.context.enumerateIndirectObjects()) {
    if (obj instanceof PDFDict && obj.get(PDFName.of("Contents"))) {
      const page = { node: Object.assign(obj, { Contents: () => obj.lookup(PDFName.of("Contents")) }) };
      text += new TextDecoder("latin1").decode(pageContent(page as never));
    }
  }
  return text;
}

describe("copia de páginas (D-277)", () => {
  it("una página eliminada no queda en el archivo aunque la enlace otra", async () => {
    const file = await linked();
    expect(await everything(file.bytes)).toContain(hexOf("SECRETO 3"));
    const { outputs } = await runClientTool("eliminar-paginas-pdf", [file], { paginas: "3" });
    const text = await everything(outputs[0].bytes);
    expect(text).not.toContain(hexOf("SECRETO 3"));
    expect(text).toContain(hexOf("SECRETO 4"));
  });

  it("los enlaces a páginas que se quedan llevan a su página", async () => {
    const { outputs } = await runClientTool("eliminar-paginas-pdf", [await linked()], { paginas: "3" });
    const doc = await open(outputs[0].bytes);
    const refs = doc.getPages().map((p) => p.ref);
    const dests = doc
      .getPage(0)
      .node.Annots()!
      .asArray()
      .map((a) => doc.context.lookup(a, PDFDict).lookup(PDFName.of("Dest")) as unknown as { get(i: number): unknown });
    expect(dests.map((d) => d.get(0))).toEqual([refs[1], expect.not.objectContaining({ tag: "PDFRef" }), refs[2]]);
    expect(dests[1].get(0)).not.toBeInstanceOf(PDFRef);
  });

  it("los campos de formulario siguen siendo campos, sin los de las páginas quitadas", async () => {
    const doc = await PDFDocument.create();
    const form = doc.getForm();
    for (let i = 1; i <= 3; i += 1) {
      const field = form.createTextField(`campo${i}`);
      field.setText(`valor${i}`);
      field.addToPage(doc.addPage([300, 300]), { x: 10, y: 10, width: 100, height: 20 });
    }
    const bytes = await doc.save();
    const file = { name: "formulario.pdf", bytes };
    const one = await runClientTool("eliminar-paginas-pdf", [file], { paginas: "2" });
    expect(
      (await open(one.outputs[0].bytes))
        .getForm()
        .getFields()
        .map((f) => f.getName()),
    ).toEqual(["campo1", "campo3"]);
    const two = await runClientTool("unir-pdf", [file, { name: "otro.pdf", bytes }], { rangos: ["1", "1"] });
    expect(
      (await open(two.outputs[0].bytes))
        .getForm()
        .getFields()
        .map((f) => f.getName()),
    ).toEqual(["campo1", "campo1 (2)"]);
  });

  it("la misma página dos veces", async () => {
    const { outputs } = await runClientTool("organizar-pdf", [await linked(2)], { orden: [2, 1, 2] });
    expect((await open(outputs[0].bytes)).getPageCount()).toBe(3);
  });

  it("el nombre impreso sale derecho en una página girada", async () => {
    const doc = await PDFDocument.create();
    doc.addPage([200, 400]).setRotation(degrees(90));
    const { outputs } = await runClientTool("unir-pdf", [{ name: "girada.pdf", bytes: await doc.save() }], {
      rangos: [],
      nombre_en_paginas: true,
      posicion_nombre: "abajo-centro",
      tamano_nombre: 10,
    });
    expect(await contentText(outputs[0].bytes, 0)).toMatch(
      /0 1 -1 0 [\d.]+ [\d.]+ Tm|[-\d.e]+ 1 -1 [-\d.e]+ [\d.]+ [\d.]+ Tm/,
    );
  });

  it("una página pequeña no se avisa como demasiado grande al dividir por tamaño", async () => {
    const { notes } = await runClientTool("dividir-pdf", [await linked(1)], {
      modo: "tamano",
      tamano_mb: 5,
      patron_nombre: "",
    });
    expect(notes).toEqual([]);
  });

  it("un PDF solo con contraseña de permisos se abre sin pedirla", async () => {
    const doc = await PDFDocument.load((await linked(2)).bytes);
    doc.encrypt({ userPassword: "", ownerPassword: "propietario", permissions: {} });
    const bytes = await doc.save();
    const { outputs } = await runClientTool("girar-pdf", [{ name: "permisos.pdf", bytes }], {
      angulo: 90,
      paginas: "todas",
      por_pagina: {},
    });
    expect((await open(outputs[0].bytes)).getPage(0).getRotation().angle).toBe(90);
  });
});
