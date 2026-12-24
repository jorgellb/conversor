// D-412: lo que se escribe con letras que las Noto no tienen (emojis, chino, árabe…). Pintor de mentira: cada letra es un
// bloque de una eme de ancho y 0,8 de alto; el de verdad (lienzo del worker) se prueba en tests/e2e/letras-f5.spec.ts.
import { readFileSync } from "node:fs";

import { PDFDict, PDFDocument, PDFName, PDFRawStream } from "@cantoo/pdf-lib";
import fontkit from "@cantoo/fontkit";
import { describe, expect, it } from "vitest";

import { applyEdits } from "../src/edit";
import { runClientTool } from "../src/index";
import { crearFactura } from "../src/invoice";
import { designForm } from "../src/forms";
import { paintMissingText, splitRuns, type LetterPainter } from "../src/letras";
import { pageContent, type FontLoader } from "../src/pdfutil";
import { onlyLabel } from "../src/redact";
import { graphemes, wrapLines } from "../src/renglones";
import { marcaDeAgua, numerar } from "../src/stamp";
import { makePdf } from "./helpers";
import { nodeRenderer } from "./pdfium-node";

const notoBytes = new Uint8Array(
  readFileSync(new URL("../../../apps/web/public/fonts/NotoSans-Regular.ttf", import.meta.url)),
);
const fontLoader: FontLoader = async () => notoBytes;
const toFile = (name: string, bytes: Uint8Array) => ({ name, bytes });

/** El texto que un lector busca y copia. */
async function pdfText(bytes: Uint8Array): Promise<string> {
  const doc = await nodeRenderer.open(bytes);
  try {
    return doc
      .text(0)
      .map((c) => c.ch)
      .join("");
  } finally {
    doc.close();
  }
}

const painted: string[] = [];
const sizes: number[] = [];
const painter: LetterPainter = {
  load: async () => undefined,
  measure: (text) => graphemes(text).length,
  paint(text, _face, px, color) {
    painted.push(text);
    sizes.push(px);
    const [width, height] = [Math.ceil(graphemes(text).length * px), Math.ceil(px * 0.8)];
    const rgb = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
    const data = new Uint8ClampedArray(width * height * 4);
    for (let i = 0; i < width * height; i += 1) data.set([...rgb, 255], i * 4);
    return { data, width, height, left: 0, top: height };
  },
};
const fonts: FontLoader = Object.assign((...args: Parameters<FontLoader>) => fontLoader(...args), { painter });

const text = (value: string, extra: object = {}) => ({
  type: "text" as const,
  x: 20,
  y: 20,
  width: 400,
  text: value,
  font: "sans" as const,
  size: 20,
  color: "#CC0000",
  ...extra,
});

const xobjects = (doc: PDFDocument, page = 0) =>
  doc.getPage(page).node.Resources()?.lookupMaybe(PDFName.of("XObject"), PDFDict)?.keys().length ?? 0;

describe("quién escribe cada tramo", () => {
  it("la fuente lo suyo; el navegador, lo demás", async () => {
    const noto = fontkit.create((await fontLoader("sans"))!) as never;
    expect(splitRuns(noto, "Añadir: 12 € · Привет Ελλάδα")).toBeNull();
    expect(splitRuns(noto, "¡Feliz 🎉🎂 a todos!")).toEqual([
      { text: "¡Feliz ", painted: false },
      { text: "🎉🎂", painted: true },
      { text: " a todos!", painted: false },
    ]);
    // Emojis compuestos, enteros: ni la familia ni el número con su tecla se parten.
    for (const one of ["👨‍👩‍👧", "🇪🇸", "1️⃣", "©️"]) expect(splitRuns(noto, one)).toEqual([{ text: one, painted: true }]);
    expect(splitRuns(noto, "中国 上海")).toEqual([{ text: "中国 上海", painted: true }]);
    // De derecha a izquierda, la frase entera: el orden de los números depende de lo que los rodea.
    expect(splitRuns(noto, "Tel: 123 مرحبا")).toEqual([{ text: "Tel: 123 مرحبا", painted: true }]);
  });
});

describe("renglones como en la pantalla", () => {
  const width = (s: string) => graphemes(s).length;
  it.each([
    ["uno dos tres", 7, ["uno dos", "tres"]],
    ["中国上海市浦东新区", 4, ["中国上海", "市浦东新", "区"]],
    ["東京都、大阪", 3, ["東京", "都、大", "阪"]],
    ["https://ejemplo.es/a", 8, ["https://", "ejemplo.", "es/a"]],
    ["anti-inflamatorio", 13, ["anti-", "inflamatorio"]],
    ["a\nb\r\nc", 9, ["a", "b", "c"]],
    ["🎉🎂🎈", 2, ["🎉🎂", "🎈"]],
  ])("%s", (value, max, lines) => {
    expect(wrapLines(value, width, max)).toEqual(lines);
  });
});

describe("en un PDF", () => {
  it("editar: se ve, se busca y el resto sigue siendo texto", async () => {
    const pages = [
      { source: 0, objects: [text("Feliz 🎉 día"), text("合同 2026", { y: 60 }), text("مرحبا", { y: 100 })] },
    ];
    const { bytes } = await applyEdits(await makePdf("a.pdf", 1), { pages }, fonts);
    const doc = await PDFDocument.load(bytes);
    expect(xobjects(doc)).toBe(3);
    const found = (await pdfText(bytes)).replace(/\s+/g, " ");
    for (const value of ["Feliz 🎉 día", "合同 2026", "مرحبا"]) expect(found).toContain(value);
  });

  it("una marca de agua en mosaico repite la misma imagen", async () => {
    const file = await makePdf("a.pdf", 2);
    const o = {
      tipo: "texto",
      texto: "機密 ✓",
      fuente: "sans",
      tamano: 40,
      color: "#000000",
      opacidad: 0.3,
      angulo: 30,
    };
    const rest = {
      escala_imagen: 50,
      posicion: "mosaico",
      espacio_x: 10,
      espacio_y: 10,
      paginas: "todas",
      capa: "encima",
    };
    const res = await marcaDeAgua([file], { ...o, ...rest, aplanar: false } as never, fonts);
    const doc = await PDFDocument.load(res.outputs[0].bytes);
    const images = doc.context
      .enumerateIndirectObjects()
      .filter(([, x]) => x instanceof PDFRawStream && x.dict.has(PDFName.of("SMask")));
    expect(images).toHaveLength(1);
    expect(xobjects(doc)).toBe(1);
    expect(
      new TextDecoder("latin1").decode(pageContent(doc.getPage(0))).match(/\/Letras\S* Do/g)!.length,
    ).toBeGreaterThan(5);
  });

  it("una marca enorme no pide un lienzo mayor de lo que admite un iPhone (16,7 megapíxeles)", async () => {
    for (const value of ["機密", "機密文書".repeat(20)]) {
      sizes.length = 0;
      const pages = [{ source: 0, objects: [text(value, { size: 900, width: 100_000 })] }];
      await applyEdits(await makePdf("a.pdf", 1), { pages }, fonts);
      expect(sizes).toHaveLength(1);
      // El pintor de verdad deja un margen alrededor: 3,2 emes de alto y una más de ancho.
      expect((value.length + 1) * sizes[0] * 3.2 * sizes[0]).toBeLessThan(16_700_000);
      expect(sizes[0]).toBeGreaterThan(24);
    }
  });

  it("sin letras que falten, el PDF sale como siempre", async () => {
    painted.length = 0;
    const o = {
      patron: "Página {NUM} de {CNT}",
      posicion: "bc",
      fuente: "sans",
      tamano: 10,
      color: "#000000",
      opacidad: 1,
    };
    const rest = { angulo: 0, margen_x: 10, margen_y: 10, primera_pagina: 1, primer_numero: 1, ultima_pagina: null };
    const more = { total_fijo: null, espejo: false, estilo: "arabigo" };
    const file = await makePdf("a.pdf", 1);
    const res = await numerar([file], { ...o, ...rest, ...more } as never, fonts);
    expect(xobjects(await PDFDocument.load(res.outputs[0].bytes))).toBe(0);
    expect(painted).toEqual([]);
  });

  it("un formulario: se rellena y se aplana en chino (antes, un error), y el valor es el escrito", async () => {
    const field = { type: "text" as const, page: 0, x: 20, y: 50, height: 60 };
    const design = {
      fields: [
        { ...field, name: "nombre", width: 130 },
        { ...field, name: "notas", y: 150, width: 100, multiline: true, defaultValue: "上海市浦东新区世纪大道一百号" },
      ],
    };
    const made = await designForm(await makePdf("f.pdf", 1), design, fonts);
    const fields = { nombre: "王小明 ✓" };
    const editable = await applyEdits(toFile("f.pdf", made.bytes), { fields }, fonts);
    const form = (await PDFDocument.load(editable.bytes)).getForm();
    expect(form.getTextField("nombre").getText()).toBe("王小明 ✓");
    expect(form.getTextField("notas").getText()).toBe("上海市浦东新区世纪大道一百号");
    expect(form.acroForm.dict.has(PDFName.of("NeedAppearances"))).toBe(false);
    const flat = await applyEdits(toFile("f.pdf", made.bytes), { fields, flatten: true }, fonts);
    const found = (await pdfText(flat.bytes)).replace(/\s+/g, "");
    expect(found).toContain("王小明✓");
    expect(found).toContain("上海市浦东新区世纪大道一百号");
    await expect(applyEdits(toFile("f.pdf", made.bytes), { fields, flatten: true }, fontLoader)).rejects.toMatchObject({
      message: "font_chars",
    });
  });
});

describe("en las demás herramientas de PDF", () => {
  const run = (slug: string, files: { name: string; bytes: Uint8Array }[], options: object) =>
    runClientTool(slug, files, options, { fonts, renderer: nodeRenderer });

  it.each([
    ["rasterizar", "機密 🔒"],
    ["eliminar", "機密 🔒"],
    ["rasterizar", "سري 12"],
    ["eliminar", "سري 12"],
    ["eliminar", "DATO סודי"],
  ])("censurar (%s) con «%s»: la etiqueta no se toma por texto sin tapar", async (metodo, texto) => {
    const areas = [
      { page: 0, x: 15, y: 130, width: 110, height: 30 },
      { page: 0, x: 15, y: 200, width: 110, height: 30 },
    ];
    const model = { areas, terminos: ["Pagina"] };
    const file = await makePdf("a.pdf", 1);
    const res = await run("redactar-pdf", [file], { color: "#000000", texto, metodo, model });
    const found = await pdfText(res.outputs[0].bytes);
    expect(found).not.toContain("Pagina");
    expect(found).toContain(graphemes(texto)[0]);
  });

  it("censurar: la comprobación sigue viendo cualquier letra de más, también con una etiqueta en hebreo", () => {
    expect(onlyLabel("OCULTO OCULTO", "OCULTO")).toBe(true);
    expect(onlyLabel("OCULTO 7", "OCULTO")).toBe(false);
    expect(onlyLabel("OTLUCO", "OCULTO")).toBe(false);
    expect(onlyLabel("סודי DATO", "DATO סודי")).toBe(true);
    expect(onlyLabel("סודי DATO סודי DATO", "DATO סודי")).toBe(true);
    for (const more of ["סודי DATO 7", "סודי DATOS", "סודי DATO DATO", "Pagina"])
      expect(onlyLabel(more, "DATO סודי")).toBe(false);
  });

  it("unir: portada, índice y pie de página con el nombre del archivo", async () => {
    const files = [await makePdf("合同 📄.pdf", 1), await makePdf("عقد.pdf", 1)];
    const base = { ordenar_por_nombre: false, rangos: [], marcadores: true, paginas_en_blanco: "ninguna" };
    const extra = { portada: true, indice: true, nombre_en_paginas: true, posicion_nombre: "abajo-derecha" };
    const { outputs } = await run("unir-pdf", files, { ...base, ...extra, tamano_nombre: 9 });
    const doc = await nodeRenderer.open(outputs[0].bytes);
    const pages = Array.from({ length: doc.pageCount }, (_, i) =>
      doc
        .text(i)
        .map((c) => c.ch)
        .join(""),
    );
    doc.close();
    expect(pages.filter((p) => p.includes("合同 📄")).length).toBeGreaterThan(1);
    expect(pages.filter((p) => p.includes("عقد")).length).toBeGreaterThan(1);
  });

  it("comparar: el informe enseña lo que cambia también en chino", async () => {
    const write = async (value: string) => {
      const pages = [{ source: 0, objects: [text(value)] }];
      return (await applyEdits(await makePdf("a.pdf", 1), { pages }, fonts)).bytes;
    };
    const files = [
      { name: "a.pdf", bytes: await write("合同 100") },
      { name: "b.pdf", bytes: await write("协议 100") },
    ];
    const { outputs } = await run("comparar-pdf", files, { ignorar_mayusculas_espacios: false });
    const found = await pdfText(outputs[0].bytes);
    expect(found).toContain("合同");
    expect(found).toContain("协议");
  });

  it("factura: el cliente y el concepto en chino, que antes eran un error", async () => {
    const party = { name: "Estudio", taxId: "B12345674", address: "Calle Mayor 1", city: "Madrid", country: "ES" };
    const line = { description: "设计 ✓", quantity: 1, unit: "ud", price: 450, discount: 0, vat: 21 };
    const invoice = {
      ...{ number: "1", issueDate: "2026-11-20", currency: "EUR", locale: "es", surcharge: false, irpf: 0 },
      issuer: party,
      customer: { ...party, name: "上海贸易有限公司", taxId: "12345678Z" },
      lines: [line],
    };
    const found = await pdfText((await crearFactura({ invoice } as never, fonts)).outputs[0].bytes);
    expect(found).toContain("上海贸易有限公司");
    expect(found).toContain("设计 ✓");
    await expect(crearFactura({ invoice } as never, fontLoader)).rejects.toMatchObject({
      message: expect.stringMatching(/^glyphs:/),
    });
  });
});

describe("en una imagen", () => {
  it("solo cambia los textos que lo necesitan, en su sitio", async () => {
    const attrs = 'font-family="Noto Sans" font-size="10" fill="#FF0000"';
    const plain = `<text x="5" y="20" ${attrs} text-anchor="start">Año</text>`;
    const pngs: Uint8Array[] = [];
    const svg = `<svg>${plain}<text x="50" y="40" ${attrs} text-anchor="middle" transform="rotate(5 1 1)">🎉🎂</text></svg>`;
    const out = await paintMissingText(svg, fonts, 4, (png) => `p${pngs.push(png)}`);
    expect(out).toBe(
      `<svg>${plain}<image x="40" y="32" width="20" height="8" preserveAspectRatio="none" href="p1" transform="rotate(5 1 1)"/></svg>`,
    );
    expect(new DataView(pngs[0].buffer).getUint32(16)).toBe(80);
    expect(await paintMissingText(svg, fontLoader, 4, () => "")).toBe(svg);
  });
});
