// Lo que es del documento y no de una página: capas, marcadores, destinos con nombre, numeración, título y adjuntos (D-377).
import {
  PDFArray,
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFName,
  PDFNumber,
  PDFRawStream,
  PDFRef,
  PDFString,
  StandardFonts,
} from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { runClientTool } from "../src/index";
import { attachmentCount, destinations } from "../src/documento";
import { arrayAt, dictAt, textOf } from "../src/objetos";
import { readTopLevelOutline } from "../src/pdfutil";
import { open } from "./helpers";
import { nodeRenderer } from "./pdfium-node";

const name = (n: string) => PDFName.of(n);
const env = { renderer: nodeRenderer };

interface ManualOptions {
  /** Cómo se dice que la capa está oculta. */
  hidden?: "OFF" | "BaseState" | "no";
  cyclic?: boolean;
}

/**
 * Manual de cinco páginas de 300 × 400: numeradas i, ii, 1, 2, 3; una capa «Borrador» con un rectángulo negro abajo; enlaces
 * por nombre (del árbol y del diccionario antiguo), dos capítulos con apartados, un adjunto, título e idioma.
 */
async function manual(tag: string, { hidden = "OFF", cyclic = false }: ManualOptions = {}) {
  const doc = await PDFDocument.create();
  const ctx = doc.context;
  const font = await doc.embedFont(StandardFonts.Helvetica);
  const layer = ctx.register(ctx.obj({ Type: "OCG", Name: PDFString.of("Borrador") }));
  for (let i = 1; i <= 5; i += 1) {
    const page = doc.addPage([300, 400]);
    page.drawText(`${tag} ${i}`, { x: 40, y: 300, size: 24, font });
    page.node.addContentStream(ctx.register(ctx.flateStream("/OC /Capa BDC 0 g 20 20 260 100 re f EMC")));
    page.node.normalizedEntries().Resources.set(name("Properties"), ctx.obj({ Capa: layer }));
  }
  const refs = doc.getPages().map((page) => page.ref);
  const link = (from: number, dest: object) =>
    doc
      .getPage(from)
      .node.addAnnot(
        ctx.register(ctx.obj({ Type: "Annot", Subtype: "Link", Rect: [40, 290, 200, 320], ...dest } as never)),
      );
  link(0, { Dest: PDFString.of("cap2") });
  link(0, { A: { S: "GoTo", D: PDFHexString.fromText("cap3") } });
  link(1, { Dest: name("viejo") });
  doc.catalog.set(
    name("Names"),
    ctx.obj({
      Dests: {
        Kids: [
          ctx.register(
            ctx.obj({
              Names: [
                PDFString.of("cap2"),
                [refs[2], "XYZ", 0, 390, 0],
                PDFString.of("cap3"),
                ctx.obj({ D: [refs[3], "Fit"] }),
              ],
            }),
          ),
        ],
      },
    }),
  );
  doc.catalog.set(name("Dests"), ctx.obj({ viejo: [refs[4], "Fit"] }));
  doc.catalog.set(
    name("OCProperties"),
    ctx.obj({
      OCGs: [layer],
      D: {
        ...(hidden === "OFF" ? { OFF: [layer] } : hidden === "BaseState" ? { BaseState: "OFF", ON: [] } : {}),
        Order: [[PDFString.of("Avisos"), layer]],
      },
    }),
  );
  doc.catalog.set(name("PageLabels"), ctx.obj({ Nums: [0, { S: "r" }, 2, { S: "D" }] }));
  doc.catalog.set(name("Lang"), PDFString.of("es-ES"));
  doc.catalog.set(name("PageMode"), name("UseOutlines"));
  doc.catalog.set(name("Metadata"), ctx.register(ctx.stream("<pdfaid:part>2</pdfaid:part>", { Type: "Metadata" })));

  const [root, one, oneA, oneB, two] = Array.from({ length: 5 }, () => ctx.nextRef());
  const item = (title: string, parent: PDFRef, dest: object, more: object = {}) =>
    ctx.obj({ Title: PDFHexString.fromText(title), Parent: parent, ...dest, ...more } as never);
  ctx.assign(root, ctx.obj({ Type: "Outlines", First: one, Last: two, Count: 4 }));
  ctx.assign(
    one,
    item(`${tag} Capítulo 1`, root, { Dest: [refs[1], "Fit"] }, { First: oneA, Last: oneB, Count: 2, Next: two }),
  );
  ctx.assign(oneA, item("Apartado 1.1", one, { Dest: [refs[1], "Fit"] }, { Next: oneB }));
  ctx.assign(
    oneB,
    item("Apartado 1.2", one, { Dest: PDFString.of("cap2") }, { Prev: oneA, F: 2, ...(cyclic ? { Next: oneA } : {}) }),
  );
  ctx.assign(two, item(`${tag} Capítulo 2`, root, { A: { S: "GoTo", D: PDFString.of("cap3") } }, { Prev: one }));
  doc.catalog.set(name("Outlines"), root);

  doc.setTitle(`Manual ${tag}`);
  doc.setAuthor("Ana");
  await doc.attach(new TextEncoder().encode("a,b"), "datos.csv", { mimeType: "text/csv" });
  return { name: `${tag.toLowerCase()}.pdf`, bytes: await doc.save() };
}

/** Marcadores como texto: «título > página», con dos espacios por nivel. */
function outline(doc: PDFDocument): string[] {
  const resolve = destinations(doc);
  const refs = doc.getPages().map((page) => page.ref);
  const walk = (parent: PDFDict | undefined, depth: number): string[] => {
    const lines: string[] = [];
    for (let node = dictAt(parent, "First"); node; node = dictAt(node, "Next")) {
      const target = resolve(node.get(name("Dest")))?.get(0);
      lines.push(`${"  ".repeat(depth)}${textOf(node.lookup(name("Title")))} > ${refs.indexOf(target as PDFRef) + 1}`);
      lines.push(...walk(node, depth + 1));
    }
    return lines;
  };
  return walk(dictAt(doc.catalog, "Outlines"), 0);
}

/** Página a la que lleva cada enlace de una página (0 si a ninguna). */
function links(doc: PDFDocument, page: number): number[] {
  const refs = doc.getPages().map((p) => p.ref);
  return arrayAt(doc.getPage(page).node, "Annots")!
    .asArray()
    .map((ref) => {
      const annot = doc.context.lookup(ref, PDFDict);
      const dest = arrayAt(annot, "Dest") ?? arrayAt(dictAt(annot, "A"), "D");
      expect(dest).toBeInstanceOf(PDFArray);
      return refs.indexOf(dest!.get(0) as PDFRef) + 1;
    });
}

const labels = (doc: PDFDocument) => dictAt(doc.catalog, "PageLabels")?.lookup(name("Nums"))?.toString();

/** Si queda algo pintado en negro macizo: el rectángulo de la capa oculta (el texto son trazos finos). */
async function layerShows(bytes: Uint8Array): Promise<boolean> {
  const session = await nodeRenderer.open(bytes);
  try {
    for (let page = 0; page < session.pageCount; page += 1) {
      const { width, height, data } = await session.render(page, 1);
      let black = 0;
      for (let i = 0; i < width * height * 4; i += 4) if (data[i] + data[i + 1] + data[i + 2] < 60) black += 1;
      if (black > 5000) return true;
    }
    return false;
  } finally {
    session.close();
  }
}

const montarOptions = (pages: [number, number][]) => ({
  docs: [{ name: "m", pages: pages.map(([file, page]) => ({ file, page, rotate: 0 })) }],
});

describe("lo que es del documento sigue al cambiar sus páginas (D-377)", () => {
  it("quitar páginas conserva marcadores, enlaces por nombre, numeración, título, idioma y adjuntos", async () => {
    const { outputs, notes } = await runClientTool("eliminar-paginas-pdf", [await manual("A")], { paginas: "2" }, env);
    const doc = await open(outputs[0].bytes);
    // El capítulo 1 empezaba en la página quitada: lleva a lo primero que queda de él.
    expect(outline(doc)).toEqual(["A Capítulo 1 > 2", "  Apartado 1.2 > 2", "A Capítulo 2 > 3"]);
    expect(links(doc, 0)).toEqual([2, 3]);
    expect(labels(doc)).toMatch(/^\[ 0 <<\s*\/S \/r\s*\/St 1\s*>> 1 <<\s*\/S \/D\s*\/St 1\s*>> \]$/);
    expect(doc.getTitle()).toBe("Manual A");
    expect(doc.getAuthor()).toBe("Ana");
    expect(textOf(doc.catalog.lookup(name("Lang")))).toBe("es-ES");
    expect(doc.catalog.get(name("PageMode"))).toBe(name("UseOutlines"));
    expect(attachmentCount(doc)).toBe(1);
    // XMP declara normas (PDF/A) que un documento rehecho ya no cumple.
    expect(doc.catalog.has(name("Metadata"))).toBe(false);
    expect(notes).toEqual([]);
  });

  it("un trozo no lleva los adjuntos y lo dice, en los dos idiomas", async () => {
    const file = await manual("A");
    const es = await runClientTool("extraer-paginas-pdf", [file], { paginas: "4-5", salida: "un_pdf" }, env);
    const doc = await open(es.outputs[0].bytes);
    expect(attachmentCount(doc)).toBe(0);
    expect(new TextDecoder("latin1").decode(es.outputs[0].bytes)).not.toContain("EmbeddedFile");
    expect(outline(doc)).toEqual(["A Capítulo 2 > 1"]);
    expect(labels(doc)).toMatch(/^\[ 0 <<\s*\/S \/D\s*\/St 2\s*>> \]$/);
    expect(es.notes).toEqual(["«a.pdf» lleva un archivo adjunto, que no se copia al resultado."]);
    const en = await runClientTool(
      "dividir-pdf",
      [file],
      { modo: "marcadores", patron_nombre: "" },
      { ...env, locale: "en" },
    );
    expect(en.notes).toEqual(["“a.pdf” has an attached file, which is not copied to the result."]);
    expect(en.outputs.map((out) => out.name)).toEqual(["a-1.pdf", "a-2.pdf", "a-3.pdf", "pdf-divididos.zip"]);
  });

  it("al cambiar el orden, la numeración y los destinos van con cada página", async () => {
    const { outputs } = await runClientTool("organizar-pdf", [await manual("A")], { orden: "5,4,3,2,1" }, env);
    const doc = await open(outputs[0].bytes);
    expect(outline(doc)).toEqual(["A Capítulo 1 > 4", "  Apartado 1.1 > 4", "  Apartado 1.2 > 3", "A Capítulo 2 > 2"]);
    expect(links(doc, 4)).toEqual([3, 2]);
    expect(labels(doc)?.match(/\/St \d/g)).toEqual(["/St 3", "/St 2", "/St 1", "/St 2", "/St 1"]);
  });

  it("una numeración que es la posición de siempre no se escribe", async () => {
    const doc = await PDFDocument.create();
    for (let i = 0; i < 3; i += 1) doc.addPage([200, 200]);
    doc.catalog.set(name("PageLabels"), doc.context.obj({ Nums: [0, { S: "D" }] }));
    const file = { name: "word.pdf", bytes: await doc.save() };
    const { outputs } = await runClientTool("eliminar-paginas-pdf", [file], { paginas: "1" }, env);
    expect(labels(await open(outputs[0].bytes))).toBeUndefined();
  });

  it("unir conserva los marcadores de cada documento, dentro del de su archivo si se pide", async () => {
    const files = [await manual("A"), await manual("B")];
    const plain = await open((await runClientTool("unir-pdf", files, { rangos: [] }, env)).outputs[0].bytes);
    expect(outline(plain).filter((line) => line.includes("Capítulo"))).toEqual([
      "A Capítulo 1 > 2",
      "A Capítulo 2 > 4",
      "B Capítulo 1 > 7",
      "B Capítulo 2 > 9",
    ]);
    expect(links(plain, 5)).toEqual([8, 9]);
    // Los números del conjunto son su posición: dos documentos no pueden tener cada uno su página 1.
    expect(labels(plain)).toBeUndefined();
    expect(attachmentCount(plain)).toBe(2);
    expect(textOf(plain.catalog.lookup(name("Lang")))).toBe("es-ES");
    const nested = await open(
      (await runClientTool("unir-pdf", files, { rangos: [], marcadores: true }, env)).outputs[0].bytes,
    );
    expect(readTopLevelOutline(nested).map((item) => [item.title, item.pageIndex])).toEqual([
      ["a", 0],
      ["b", 5],
    ]);
    expect(outline(nested).slice(5, 8)).toEqual(["b > 6", "  B Capítulo 1 > 7", "    Apartado 1.1 > 7"]);
    expect(dictAt(nested.catalog, "Outlines")!.lookup(name("Count"), PDFNumber).asNumber()).toBe(10);
  });

  it("montar no repite las letras en cada página y mantiene los enlaces entre ellas", async () => {
    const files = [await manual("A"), await manual("B")];
    const pages: [number, number][] = [0, 2, 3, 4].map((page) => [0, page]);
    const { outputs } = await runClientTool("montar-pdf", files, montarOptions([...pages, [1, 2]]), env);
    const doc = await open(outputs[0].bytes);
    expect(links(doc, 0)).toEqual([2, 3]);
    const fonts = doc.context
      .enumerateIndirectObjects()
      .filter(([, obj]) => obj instanceof PDFDict && obj.get(name("Type")) === name("Font"));
    expect(fonts).toHaveLength(2);
    expect(outline(doc)).toEqual([
      "A Capítulo 1 > 2",
      "  Apartado 1.2 > 2",
      "A Capítulo 2 > 3",
      "B Capítulo 1 > 5",
      "  Apartado 1.2 > 5",
    ]);
    const alone = await runClientTool("montar-pdf", [files[0]], montarOptions(pages), env);
    expect((await open(alone.outputs[0].bytes)).getTitle()).toBe("Manual A");
  });

  it("cambiar el tamaño de la hoja conserva marcadores y numeración, y deja fuera lo que no se ve", async () => {
    const doc = await PDFDocument.load((await manual("A")).bytes);
    doc
      .getPage(0)
      .node.addAnnot(
        doc.context.register(
          doc.context.obj({ Type: "Annot", Subtype: "Text", Rect: [0, 0, 9, 9], Contents: PDFString.of("RESERVADO") }),
        ),
      );
    const file = { name: "a.pdf", bytes: await doc.save() };
    const options = { tamano: "A4", orientacion: "auto", contenido: "escalar", paginas: "" };
    const { outputs } = await runClientTool("cambiar-tamano-pagina-pdf", [file], options, env);
    const out = await open(outputs[0].bytes);
    expect(outline(out)).toEqual(["A Capítulo 1 > 2", "  Apartado 1.1 > 2", "  Apartado 1.2 > 3", "A Capítulo 2 > 4"]);
    expect(labels(out)).toContain("/r");
    expect(out.getTitle()).toBe("Manual A");
    const texts = out.context
      .enumerateIndirectObjects()
      .flatMap(([, obj]) => (obj instanceof PDFDict ? textOf(obj.lookup(name("Contents"))) : ""));
    expect(texts).not.toContain("RESERVADO");
  });

  it("un índice de marcadores que se muerde la cola no cuelga la herramienta", async () => {
    const file = await manual("A", { cyclic: true });
    const { outputs } = await runClientTool("eliminar-paginas-pdf", [file], { paginas: "5" }, env);
    expect(outline(await open(outputs[0].bytes))).toHaveLength(4);
  });
});

describe("las capas ocultas siguen ocultas (D-377)", () => {
  const sheet = { formularios_anotaciones: true, paginas: "", papel: "A4", orden: "horizontal", bordes: false };
  const tools: [string, Record<string, unknown>][] = [
    ["eliminar-paginas-pdf", { paginas: "2" }],
    ["extraer-paginas-pdf", { paginas: "1-3", salida: "un_pdf" }],
    ["organizar-pdf", { orden: "2,1" }],
    ["unir-pdf", { rangos: [] }],
    ["montar-pdf", montarOptions([[0, 1]])],
    ["cortar-paginas-por-la-mitad", { corte: "vertical", orden: "izq_der" }],
    ["cambiar-tamano-pagina-pdf", { tamano: "A4", orientacion: "auto", contenido: "escalar", paginas: "" }],
    ["varias-paginas-por-hoja", { por_hoja: 2, orden: "horizontal", hoja: "A4", orientacion: "auto", margenes: 0 }],
    [
      "folleto-pdf",
      { papel: "a4_a5", encuadernacion: "izquierda", medianil: 0, hojas_por_cuadernillo: 0, salida: "pdf" },
    ],
    [
      "folleto-pdf",
      { papel: "a4_a5", encuadernacion: "izquierda", medianil: 0, hojas_por_cuadernillo: 0, salida: "manual" },
    ],
    ["imprimir-pdf", { ...sheet, por_hoja: 1, doble_cara: "no" }],
    ["imprimir-pdf", { ...sheet, por_hoja: 2, doble_cara: "manual" }],
  ];

  it.each(tools)("%s %o", { timeout: 30_000 }, async (slug, options) => {
    for (const hidden of ["OFF", "BaseState"] as const) {
      const { outputs } = await runClientTool(slug, [await manual("A", { hidden })], options, env);
      for (const out of outputs.filter((o) => o.name.endsWith(".pdf")))
        expect(await layerShows(out.bytes), `${out.name} ${hidden}`).toBe(false);
    }
  });

  it("y las visibles, visibles: también al unir un documento que la oculta con otro que la enseña", async () => {
    const [off, on] = [await manual("A"), await manual("B", { hidden: "no" })];
    expect(await layerShows(on.bytes)).toBe(true);
    const { outputs } = await runClientTool("unir-pdf", [off, on], { rangos: ["1", "1"] }, env);
    expect(await layerShows(outputs[0].bytes)).toBe(true);
    const doc = await open(outputs[0].bytes);
    const layers = dictAt(doc.catalog, "OCProperties");
    expect(arrayAt(layers, "OCGs")!.size()).toBe(2);
    expect(arrayAt(dictAt(layers, "D"), "OFF")!.size()).toBe(1);
    expect(dictAt(layers, "D")!.lookup(name("Order"))!.toString()).toContain("(Avisos)");
  });
});

describe("formularios de varios documentos (D-377)", () => {
  /** Un campo de texto con su propia letra de formulario y un total que se calcula. */
  async function form(fontName: string, base: StandardFonts) {
    const doc = await PDFDocument.create();
    const font = await doc.embedFont(base);
    const page = doc.addPage([300, 300]);
    const fields = ["cantidad", "año (total)"].map((title, i) => {
      const field = doc.getForm().createTextField(title);
      field.addToPage(page, { x: 10, y: 10 + i * 40, width: 100, height: 20, font });
      field.acroField.dict.delete(name("DA"));
      return field.ref;
    });
    const acro = dictAt(doc.catalog, "AcroForm")!;
    acro.set(name("DR"), doc.context.obj({ Font: { [fontName]: font.ref } }));
    acro.set(name("DA"), PDFString.of(`/${fontName} 11 Tf 0 g`));
    acro.set(name("CO"), doc.context.obj([fields[1]]));
    return { name: `${fontName}.pdf`, bytes: await doc.save({ updateFieldAppearances: false }) };
  }

  it("cada campo conserva su letra, su nombre y su cálculo", async () => {
    const files = [await form("Uno", StandardFonts.Helvetica), await form("Dos", StandardFonts.TimesRoman)];
    const { outputs } = await runClientTool("unir-pdf", files, { rangos: [] }, env);
    const doc = await open(outputs[0].bytes);
    const acro = dictAt(doc.catalog, "AcroForm")!;
    const fonts = dictAt(dictAt(acro, "DR"), "Font")!;
    expect(fonts.keys().map(String).sort()).toEqual(["/Dos", "/Uno"]);
    const fields = arrayAt(acro, "Fields")!.asArray();
    const dicts = fields.map((ref) => doc.context.lookup(ref, PDFDict));
    expect(dicts.map((dict) => textOf(dict.lookup(name("T"))))).toEqual([
      "cantidad",
      "año (total)",
      "cantidad (2)",
      "año (total) (2)",
    ]);
    expect(dicts.map((dict) => textOf(dict.lookup(name("DA"))))).toEqual(["", "", "/Dos 11 Tf 0 g", "/Dos 11 Tf 0 g"]);
    expect(arrayAt(acro, "CO")!.asArray()).toEqual([fields[1], fields[3]]);
  });
});

it("los contenidos de página no se tocan", async () => {
  const file = await manual("A");
  const { outputs } = await runClientTool("eliminar-paginas-pdf", [file], { paginas: "5" }, env);
  const streams = (doc: PDFDocument, page: number) => {
    const contents = doc.getPage(page).node.Contents();
    const list = contents instanceof PDFArray ? contents.asArray().map((ref) => doc.context.lookup(ref)) : [contents];
    return list.map((stream) => (stream instanceof PDFRawStream ? stream.contents.length : -1));
  };
  expect(streams(await open(outputs[0].bytes), 0)).toEqual(streams(await open(file.bytes), 0));
});
