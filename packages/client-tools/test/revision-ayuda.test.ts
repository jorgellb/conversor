// Defectos encontrados al revisar los textos de ayuda (2026-12-09): el orden de organizar-pdf, los ZIP que no declaraba el
// registro y la contraseña escrita en las opciones de las herramientas que también van al servidor.
import { readFileSync } from "node:fs";
import path from "node:path";

import { PDFDocument } from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { runClientTool } from "../src/index";
import { parsePageOrder } from "../src/ranges";
import { makePdf, open, widths } from "./helpers";
import { JPEG_40x20, PNG_30x30, b64 } from "./images.fixture";

type Tool = {
  slug_es: string;
  outputs: string[];
  options_schema: { properties: Record<string, { default?: unknown }> };
};
const REGISTRY: Tool[] = JSON.parse(
  readFileSync(path.join(import.meta.dirname, "..", "..", "registry", "registry.json"), "utf-8"),
).tools;

function defaults(slug: string): Record<string, unknown> {
  const tool = REGISTRY.find((t) => t.slug_es === slug)!;
  return Object.fromEntries(Object.entries(tool.options_schema.properties).map(([k, p]) => [k, p.default ?? null]));
}

describe("organizar-pdf: el orden admite rangos", () => {
  it("despliega los rangos, también hacia atrás, y respeta repeticiones", () => {
    expect(parsePageOrder("3, 1-2, 6-4, 3")).toEqual([3, 1, 2, 6, 5, 4, 3]);
    expect(parsePageOrder(" 2 ,, 1 ")).toEqual([2, 1]);
    expect(parsePageOrder("")).toEqual([]);
  });

  it("rechaza con INVALID_OPTIONS lo que no entiende o se sale del documento", () => {
    for (const bad of ["1-3, x", "1-", "-2", "0", "2-0", "1–3", "1.5"])
      expect(() => parsePageOrder(bad), bad).toThrow(expect.objectContaining({ code: "INVALID_OPTIONS" }));
    expect(() => parsePageOrder("1-7", 6)).toThrow(expect.objectContaining({ code: "INVALID_OPTIONS" }));
    // Sin conocer el documento, un rango enorme no llega a desplegarse.
    expect(() => parsePageOrder("1-999999999")).toThrow(expect.objectContaining({ code: "INVALID_OPTIONS" }));
  });

  it("ordena con el texto del formulario y no pierde páginas en silencio", async () => {
    const file = await makePdf("o.pdf", 6);
    const res = await runClientTool("organizar-pdf", [file], { orden: "4-6, 1-3", invertir: false, intercalar: false });
    expect(await widths(res.outputs[0].bytes)).toEqual([3, 4, 5, 0, 1, 2]);
    const back = await runClientTool("organizar-pdf", [file], { orden: "6-1", invertir: false, intercalar: false });
    expect(await widths(back.outputs[0].bytes)).toEqual([5, 4, 3, 2, 1, 0]);
    // Antes, «1-3» se descartaba y el resultado salía solo con las páginas 5 y 6.
    await expect(
      runClientTool("organizar-pdf", [file], { orden: "1-3, cinco, 6", invertir: false, intercalar: false }),
    ).rejects.toMatchObject({ code: "INVALID_OPTIONS" });
    await expect(
      runClientTool("organizar-pdf", [file], { orden: "1-9", invertir: false, intercalar: false }),
    ).rejects.toMatchObject({ code: "INVALID_OPTIONS" });
  });
});

describe("las que devuelven un ZIP con varios archivos lo declaran en el registro", () => {
  const pdfTools: [string, Record<string, unknown>][] = [
    ["eliminar-paginas-pdf", { paginas: "1" }],
    ["organizar-pdf", {}],
    ["numerar-paginas-pdf", {}],
    ["marca-de-agua-pdf", {}],
  ];
  it.each(pdfTools)("%s", async (slug, extra) => {
    const files = [await makePdf("a.pdf", 2), await makePdf("b.pdf", 2)];
    const res = await runClientTool(slug, files, { ...defaults(slug), ...extra });
    expect(res.outputs.some((o) => o.name.endsWith(".zip"))).toBe(true);
    expect(REGISTRY.find((t) => t.slug_es === slug)!.outputs).toContain("zip");
  });

  it.each(["imagenes-a-pdf", "jpg-a-pdf", "png-a-pdf"])("%s sin unir", async (slug) => {
    const files =
      slug === "png-a-pdf"
        ? [
            { name: "a.png", bytes: b64(PNG_30x30) },
            { name: "b.png", bytes: b64(PNG_30x30) },
          ]
        : [
            { name: "a.jpg", bytes: b64(JPEG_40x20) },
            { name: "b.jpg", bytes: b64(JPEG_40x20) },
          ];
    const res = await runClientTool(slug, files, { ...defaults(slug), unir: false });
    expect(res.outputs.map((o) => o.name.split(".").pop())).toEqual(["pdf", "pdf", "zip"]);
    expect(REGISTRY.find((t) => t.slug_es === slug)!.outputs).toEqual(["pdf", "zip"]);
  });
});

describe("la contraseña de las opciones también vale en el navegador", () => {
  async function encrypted(): Promise<Uint8Array> {
    const doc = await PDFDocument.load((await makePdf("c.pdf", 2)).bytes);
    doc.encrypt({ userPassword: "abrir", ownerPassword: "dueno" });
    return doc.save();
  }

  it("girar-pdf con «Contraseña del PDF» no vuelve a pedirla; la del archivo manda", async () => {
    const opts = { ...defaults("girar-pdf"), angulo: 90 };
    expect(opts).toHaveProperty("contrasena");
    const locked = { name: "c.pdf", bytes: await encrypted() };
    const plain = await makePdf("p.pdf", 1);
    const res = await runClientTool("girar-pdf", [locked, plain], { ...opts, contrasena: "abrir" });
    expect((await open(res.outputs[0].bytes)).getPage(0).getRotation().angle).toBe(90);
    // El PDF sin contraseña no se toca antes de la herramienta.
    expect((await open(res.outputs[1].bytes)).getPage(0).getRotation().angle).toBe(90);
    await expect(runClientTool("girar-pdf", [locked], { ...opts, contrasena: "mala" })).rejects.toMatchObject({
      code: "WRONG_PASSWORD",
    });
    const own = await runClientTool(
      "girar-pdf",
      [locked],
      { ...opts, contrasena: "mala" },
      { passwords: { "c.pdf": "abrir" } },
    );
    expect(own.outputs[0].name).toBe("c.pdf");
  });
});
