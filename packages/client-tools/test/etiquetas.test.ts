// Las etiquetas de accesibilidad siguen a las páginas: al quitarlas, ordenarlas, unirlas o cambiarlas de tamaño (D-384).
import {
  PDFArray,
  PDFDict,
  PDFDocument,
  PDFName,
  PDFNumber,
  PDFRef,
  PDFStream,
  PDFString,
  StandardFonts,
  type PDFObject,
} from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import type { InFile } from "../src/common";
import { runClientTool } from "../src/index";
import { arrayAt, dictAt, name, textOf } from "../src/objetos";
import { makePdf, open } from "./helpers";
import { nodeRenderer } from "./pdfium-node";

const env = { renderer: nodeRenderer };

/**
 * Cuatro páginas. 1: título y principio de un párrafo que acaba en la 2 (con un texto que lo sustituye entero). 2: cabecera de
 * una tabla que sigue en la 3, con una celda vacía. 4: una imagen descrita y un enlace que lleva al título.
 */
async function report(tag: string, { heading = "H1", lang = "es-ES", cyclic = false } = {}): Promise<InFile> {
  const doc = await PDFDocument.create();
  const ctx = doc.context;
  const font = await doc.embedFont(StandardFonts.Helvetica);
  const counts = [2, 3, 1, 2];
  counts.forEach((count, i) => {
    const page = doc.addPage([300, 400]);
    page.drawText(`${tag}${i + 1}`, { x: 20, y: 380, size: 8, font });
    const marks = Array.from({ length: count }, (_, m) => `/P <</MCID ${m}>> BDC 0 0 ${m + 5} 5 re f EMC`);
    page.node.addContentStream(ctx.register(ctx.flateStream(marks.join(" "))));
    page.node.set(name("StructParents"), PDFNumber.of(i));
  });
  const refs = doc.getPages().map((page) => page.ref);
  const root = ctx.nextRef();
  type Entries = Record<string, unknown>;
  const element = (S: string, P: PDFRef, entries: Entries, kids: (ref: PDFRef) => unknown[]): PDFRef => {
    const ref = ctx.nextRef();
    ctx.assign(ref, ctx.obj({ Type: "StructElem", S, P, ...entries, K: kids(ref) } as never));
    return ref;
  };
  const text = (value: string) => PDFString.of(value);
  let title: PDFRef;
  let link: PDFRef;
  const top = element("Document", root, {}, (all) => {
    title = element("Capitulo", all, { Pg: refs[0], ID: text("titulo") }, () => [0]);
    const table = element("Table", all, {}, (t) => [
      element("TR", t, {}, (r) => [
        element("TH", r, { Pg: refs[1], ID: text("col") }, () => [1]),
        element("TH", r, { Pg: refs[1] }, () => [2]),
      ]),
      element("TR", t, {}, (r) => [
        element("TD", r, {}, () => []),
        element("TD", r, { Pg: refs[2], A: { O: "Table", Headers: [text("col")], ColSpan: 1 } }, () => [0]),
      ]),
    ]);
    link = ctx.register(
      ctx.obj({
        Type: "Annot",
        Subtype: "Link",
        Rect: [0, 0, 9, 9],
        StructParent: 9,
        A: { S: "GoTo", D: [refs[0], "Fit"], SD: [title, "Fit"] },
      }),
    );
    doc.getPage(3).node.addAnnot(link);
    return [
      title,
      element("P", all, { Pg: refs[0], ActualText: text(`${tag} uno y dos`) }, () => [
        1,
        { Type: "MCR", Pg: refs[1], MCID: 0 },
      ]),
      table,
      element("Figure", all, { Pg: refs[3], Alt: text(`${tag} foto`) }, () => [0]),
      element("Link", all, { Pg: refs[3] }, () => [1, { Type: "OBJR", Obj: link }]),
      ...(cyclic ? [all] : []),
    ];
  });
  ctx.assign(root, ctx.obj({ Type: "StructTreeRoot", K: top, RoleMap: { Capitulo: heading } } as never));
  doc.catalog.set(name("StructTreeRoot"), root);
  doc.catalog.set(name("MarkInfo"), ctx.obj({ Marked: true }));
  doc.catalog.set(name("Lang"), text(lang));
  return { name: `${tag}.pdf`, bytes: await doc.save() };
}

type Tree = string | [string, ...Tree[]];

/** El árbol, con cada trozo como «página:número», después de comprobar que páginas, enlaces y elementos se señalan entre sí. */
function tree(doc: PDFDocument): Tree[] {
  const ctx = doc.context;
  const root = dictAt(doc.catalog, "StructTreeRoot")!;
  const roles = dictAt(root, "RoleMap");
  const nums = arrayAt(dictAt(root, "ParentTree"), "Nums")!;
  const owners = new Map<number, PDFObject>();
  for (let i = 0; i < nums.size(); i += 2) owners.set((nums.get(i) as PDFNumber).asNumber(), nums.get(i + 1));
  const pages = new Map(doc.getPages().map((page, i) => [page.ref, i + 1]));
  const numberOf = (holder: PDFObject | undefined, key: string) => {
    const dict = holder instanceof PDFStream ? holder.dict : (holder as PDFDict);
    return (dict.get(name(key)) as PDFNumber).asNumber();
  };
  let found = 0;
  const walk = (raw: PDFObject, parent: PDFRef, page?: PDFRef): Tree => {
    const kid = raw instanceof PDFRef ? ctx.lookup(raw) : raw;
    const dict = kid instanceof PDFDict ? kid : undefined;
    const at = (dict?.get(name("Pg")) as PDFRef | undefined) ?? page;
    const type = dict?.get(name("Type"));
    if (type === name("OBJR")) {
      const object = dict!.get(name("Obj")) as PDFRef;
      expect(arrayAt(doc.getPages()[pages.get(at!)! - 1].node, "Annots")!.asArray()).toContain(object);
      expect(owners.get(numberOf(ctx.lookup(object), "StructParent"))).toBe(parent);
      return `${pages.get(at!)}:enlace`;
    }
    if (kid instanceof PDFNumber || type === name("MCR")) {
      const mcid = kid instanceof PDFNumber ? kid.asNumber() : numberOf(dict, "MCID");
      const holder = (dict?.get(name("Stm")) as PDFRef | undefined) ?? at!;
      const list = ctx.lookup(owners.get(numberOf(ctx.lookup(holder), "StructParents")) as PDFRef, PDFArray);
      expect(list.get(mcid)).toBe(parent);
      found += 1;
      return `${pages.get(at!)}:${mcid}`;
    }
    const role = dict!.get(name("S")) as PDFName;
    const kids = dict!.lookup(name("K"));
    const list = kids instanceof PDFArray ? kids.asArray() : kids ? [dict!.get(name("K"))!] : [];
    list.forEach((item) => {
      const inside = item instanceof PDFRef ? ctx.lookup(item) : undefined;
      if (inside instanceof PDFDict) expect(inside.get(name("P"))).toBe(raw);
    });
    const standard = (roles?.get(role) as PDFName | undefined) ?? role;
    return [standard.decodeText(), ...list.map((item) => walk(item, raw as PDFRef, at))];
  };
  const result = [walk(root.get(name("K"))!, dictAt(doc.catalog, "StructTreeRoot") as never)];
  const listed = [...owners.values()].flatMap((value) => {
    const list = ctx.lookup(value);
    return list instanceof PDFArray ? list.asArray().filter((item) => item instanceof PDFRef) : [];
  });
  expect(listed.length).toBe(found);
  return result;
}

const elements = (doc: PDFDocument, role: string): PDFDict[] =>
  doc.context
    .enumerateIndirectObjects()
    .flatMap(([, item]) =>
      item instanceof PDFDict &&
      item.get(name("Type")) === name("StructElem") &&
      item.get(name("S"))?.toString().startsWith(`/${role}`)
        ? [item]
        : [],
    );

const everything = (doc: PDFDocument): string =>
  doc.context
    .enumerateIndirectObjects()
    .map(([, item]) => item.toString())
    .join("\n");

async function result(slug: string, files: InFile[], options: object, output = 0): Promise<PDFDocument> {
  const { outputs } = await runClientTool(slug, files, options as never, env);
  return open(outputs[output].bytes);
}

const untagged = (doc: PDFDocument) =>
  !doc.catalog.has(name("StructTreeRoot")) &&
  !doc.catalog.has(name("MarkInfo")) &&
  !/StructParent/.test(everything(doc));

const join = { ordenar_por_nombre: false, rangos: [], marcadores: true, paginas_en_blanco: "ninguna", portada: false };
const plain = { ...join, indice: false, nombre_en_paginas: false, posicion_nombre: "abajo-derecha", tamano_nombre: 9 };

describe("etiquetas de accesibilidad", () => {
  it("siguen igual si no se quita nada", async () => {
    const source = await report("A");
    const doc = await result("organizar-pdf", [source], { orden: "1-4", invertir: false, intercalar: false });
    expect(tree(doc)).toEqual([
      [
        "Document",
        ["H1", "1:0"],
        ["P", "1:1", "2:0"],
        ["Table", ["TR", ["TH", "2:1"], ["TH", "2:2"]], ["TR", ["TD"], ["TD", "3:0"]]],
        ["Figure", "4:0"],
        ["Link", "4:1", "4:enlace"],
      ],
    ]);
    expect(textOf(elements(doc, "P")[0].lookup(name("ActualText")))).toBe("A uno y dos");
    expect(dictAt(doc.catalog, "MarkInfo")!.get(name("Marked"))!.toString()).toBe("true");
  });

  it("al quitar páginas se quedan las de las demás, sin nada de lo que decían las quitadas", async () => {
    const doc = await result("eliminar-paginas-pdf", [await report("A")], { paginas: "2, 4" });
    expect(tree(doc)).toEqual([["Document", ["H1", "1:0"], ["P", "1:1"], ["Table", ["TR", ["TD"], ["TD", "2:0"]]]]]);
    // El texto que sustituía al párrafo entero diría también lo de la página 2, y la cabecera de la celda ya no está.
    expect(everything(doc)).not.toMatch(/uno y dos|foto|Headers/);
    expect(everything(doc)).toContain("ColSpan");
  });

  it("se leen en el orden nuevo de las páginas, también si una se repite", async () => {
    const doc = await result("organizar-pdf", [await report("A")], {
      orden: "4, 1, 1",
      invertir: false,
      intercalar: false,
    });
    expect(tree(doc)).toEqual([
      [
        "Document",
        ["Figure", "1:0"],
        ["Link", "1:1", "1:enlace"],
        ["H1", "2:0"],
        ["P", "2:1"],
        ["H1", "3:0"],
        ["P", "3:1"],
      ],
    ]);
    const ids = arrayAt(dictAt(dictAt(doc.catalog, "StructTreeRoot"), "IDTree"), "Names")!;
    expect(ids.asArray().flatMap((item) => (item instanceof PDFRef ? [] : [textOf(item)]))).toEqual([
      "titulo",
      "titulo_2",
    ]);
  });

  it("un enlace a un elemento de otra página no trae lo que se ha quitado", async () => {
    const doc = await result("extraer-paginas-pdf", [await report("A")], { paginas: "4", salida: "un_pdf" });
    expect(tree(doc)).toEqual([["Document", ["Figure", "1:0"], ["Link", "1:1", "1:enlace"]]]);
    expect(everything(doc)).not.toMatch(/uno y dos|titulo/);
    const each = await report("A");
    const last = await result("extraer-paginas-pdf", [each], { paginas: "todas", salida: "un_pdf_por_pagina" }, 3);
    expect(tree(last)).toEqual(tree(doc));
  });

  it("al unir, cada documento conserva las suyas, con sus tipos y su idioma", async () => {
    const files = [await report("A"), await report("B", { heading: "H2", lang: "en-US" })];
    const doc = await result("unir-pdf", files, plain);
    const [all] = tree(doc) as [string, ...Tree[]][];
    expect(all[0]).toBe("Document");
    expect((all.slice(1) as [string, ...Tree[]][]).map((item) => [item[0], item[1], item.length])).toEqual([
      ["Document", ["H1", "1:0"], 6],
      ["Document", ["H2", "5:0"], 6],
    ]);
    expect(textOf(doc.catalog.lookup(name("Lang")))).toBe("es-ES");
    expect(
      elements(doc, "Document")
        .map((item) => textOf(item.lookup(name("Lang"))))
        .sort(),
    ).toEqual(["", "en-US", "es-ES"]);
    const headers = elements(doc, "TD").flatMap((item) => arrayAt(dictAt(item, "A"), "Headers")?.asArray() ?? []);
    expect(headers.map((item) => textOf(item))).toEqual(["col", "col_2"]);
  });

  it("la portada y el índice que añade Unir también se leen", async () => {
    const files = [await report("A"), await report("B")];
    const doc = await result("unir-pdf", files, { ...plain, portada: true, indice: true, nombre_en_paginas: true });
    const [all] = tree(doc) as [string, ...Tree[]][];
    expect(all.slice(1, 4)).toEqual([
      ["H1", "1:32"],
      ["TOC", ["TOCI", ["Link", "1:0", "1:enlace"]], ["TOCI", ["Link", "1:1", "1:enlace"]]],
      ["H1", "2:0"],
    ]);
  });

  it("con un documento sin etiquetar no se queda ninguna: un lector de pantalla se lo saltaría entero", async () => {
    expect(untagged(await result("unir-pdf", [await report("A"), await makePdf("b.pdf", 2)], plain))).toBe(true);
  });

  it("siguen al cambiar el tamaño, y no al cortar las hojas por la mitad", async () => {
    const size = { ancho: 0, alto: 0, unidad: "mm", orientacion: "auto", paginas: "todas", contenido: "escalar" };
    const doc = await result("cambiar-tamano-pagina-pdf", [await report("A")], { tamano: "A5", ...size });
    const [all] = tree(doc) as [string, ...Tree[]][];
    expect(all.slice(1, 3)).toEqual([
      ["H1", "1:0"],
      ["P", "1:1", "2:0"],
    ]);
    const half = { corte: "vertical", orden: "izq_der" };
    expect(untagged(await result("cortar-paginas-por-la-mitad", [await report("A")], half))).toBe(true);
  });

  it("al montar se intercalan como las páginas, y una foto es una imagen", async () => {
    const png = Uint8Array.from(
      atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="),
      (c) => c.charCodeAt(0),
    );
    const files = [await report("A"), await report("B"), { name: "foto.png", bytes: png }];
    const pages = [
      [0, 0],
      [1, 0],
      [2, 0],
      [0, 3],
    ].map(([file, page]) => ({ file, page, rotate: 0 }));
    const doc = await result("montar-pdf", files, { docs: [{ name: "x", pages }] });
    expect(tree(doc)).toEqual([
      [
        "Document",
        ["Document", ["H1", "1:0"], ["P", "1:1"]],
        ["Document", ["H1", "2:0"], ["P", "2:1"]],
        ["Figure", "3:0"],
        ["Document", ["Figure", "4:0"], ["Link", "4:1", "4:enlace"]],
      ],
    ]);
  });

  it("un árbol que da vueltas sobre sí mismo no la bloquea", async () => {
    const doc = await result("eliminar-paginas-pdf", [await report("A", { cyclic: true })], { paginas: "2-4" });
    expect(tree(doc)).toEqual([["Document", ["H1", "1:0"], ["P", "1:1"]]]);
  });
});
