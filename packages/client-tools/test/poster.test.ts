// poster-en-varias-hojas (D-461): las hojas, pegadas con su solape, dan otra vez la imagen entera y a su medida.
import { PDFDocument, PDFName, degrees, rgb } from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { runClientTool } from "../src/index";
import { planPoster, type PosterOptions } from "../src/poster";
import type { Raster } from "../src/render";
import { nodeCodec } from "./image-node";
import { nodeRenderer } from "./pdfium-node";

const MM = 72 / 25.4;
const OPTIONS: PosterOptions = {
  medida: "hojas",
  hojas: 2,
  ancho_cm: 60,
  hoja: "A4",
  orientacion: "auto",
  solape: 10,
  margen: 10,
  marcas: true,
  paginas: "todas",
};
const run = (files: { name: string; bytes: Uint8Array }[], options: Partial<PosterOptions> = {}) =>
  runClientTool("poster-en-varias-hojas", files, { ...OPTIONS, ...options });
const A4 = { width: 210 * MM, height: 297 * MM };

/** Una página con un cuadro de cada color en una rejilla de 4 × 6: el color dice dónde está. */
async function grid(rotate = 0): Promise<{ name: string; bytes: Uint8Array }> {
  const doc = await PDFDocument.create();
  const page = doc.addPage([400, 600]);
  for (let x = 0; x < 4; x += 1)
    for (let y = 0; y < 6; y += 1)
      page.drawRectangle({
        x: x * 100,
        y: y * 100,
        width: 100,
        height: 100,
        color: rgb(0.1 + x * 0.2, 0.1 + y * 0.15, 0.5),
      });
  page.setRotation(degrees(rotate));
  return { name: "mapa.pdf", bytes: await doc.save() };
}

describe("cuántas hojas", () => {
  it("por hojas de ancho: llena el ancho justo y calcula el alto", () => {
    const p = planPoster(A4, OPTIONS);
    expect([p.cols, p.rows]).toEqual([2, 2]);
    expect(p.width).toBeCloseTo((190 * 2 - 10) * MM, 5);
    expect(p.height / p.width).toBeCloseTo(297 / 210, 5);
    // Una Carta en hojas A4, en 2 × 2 como la página, y no en ocho hojas tumbadas que se aprovechan un poco mejor.
    expect(planPoster({ width: 612, height: 792 }, OPTIONS)).toMatchObject({ cols: 2, rows: 2 });
    // Una foto apaisada gasta menos papel con las hojas tumbadas.
    expect(planPoster({ width: 277, height: 190 }, { ...OPTIONS, solape: 0 })).toMatchObject({ cols: 2, rows: 2 });
    expect(planPoster({ width: 277, height: 190 }, { ...OPTIONS, solape: 0 }).sheet[0]).toBeGreaterThan(800);
  });
  it("por centímetros y a tamaño real", () => {
    const wide = planPoster(A4, { ...OPTIONS, medida: "ancho", ancho_cm: 60 });
    expect(wide.width / MM).toBeCloseTo(600, 5);
    const a1 = { width: 594 * MM, height: 841 * MM };
    const real = planPoster(a1, { ...OPTIONS, medida: "real" });
    expect(real.width).toBe(a1.width);
    expect(real.cols * real.rows).toBeLessThanOrEqual(15);
    // Un A4 que cabe justo en lo que se imprime de un A4 no gasta dos hojas.
    const fits = { width: 190 * MM, height: 277 * MM };
    expect(planPoster(fits, { ...OPTIONS, medida: "real" })).toMatchObject({ cols: 1, rows: 1 });
  });
  it("lo que no puede ser lo dice", () => {
    expect(() => planPoster(A4, { ...OPTIONS, hoja: "A6", margen: 30, solape: 50 })).toThrow("poster_room");
    expect(() => planPoster(A4, { ...OPTIONS, medida: "ancho", ancho_cm: 1000 })).toThrow(/^poster_sheets:\d+>300$/);
  });
});

describe("las hojas pegadas", () => {
  /** Pinta cada hoja, la recorta por las marcas y la pone en su sitio, como quien la pega. */
  async function glue(bytes: Uint8Array, cols: number, rows: number, o = OPTIONS) {
    const doc = await PDFDocument.load(bytes);
    const [SW, SH] = [doc.getPage(0).getWidth() / MM, doc.getPage(0).getHeight() / MM].map((v) => Math.round(v * 2));
    const [m, lap] = [o.margen * 2, o.solape * 2];
    const [w, h] = [SW - 2 * m, SH - 2 * m];
    const W = cols * w - (cols - 1) * lap;
    const H = rows * h - (rows - 1) * lap;
    const wall = new Uint8Array(W * H * 3);
    let clash = 0;
    const seen = new Uint8Array(W * H);
    const reader = await nodeRenderer.open(bytes);
    const pages: Raster[] = [];
    for (let i = 0; i < reader.pageCount; i += 1) pages.push(await reader.render(i, 2 / MM)); // 2 píxeles por milímetro
    reader.close();
    expect(pages).toHaveLength(cols * rows);
    for (const [i, page] of pages.entries()) {
      const [row, col] = [Math.floor(i / cols), i % cols];
      for (let y = 1; y < h - 1; y += 1)
        for (let x = 1; x < w - 1; x += 1) {
          const from = ((y + m) * page.width + x + m) * 4;
          const to = (row * (h - lap) + y) * W + col * (w - lap) + x;
          const rgbOf = [0, 1, 2].map((c) => page.data[from + c]);
          if (seen[to] && rgbOf.some((v, c) => Math.abs(v - wall[to * 3 + c]) > 40)) clash += 1;
          seen[to] = 1;
          wall.set(rgbOf, to * 3);
        }
    }
    const at = (x: number, y: number) => [...wall.slice((y * W + x) * 3, (y * W + x) * 3 + 3)];
    return { W, H, clash, at };
  }

  it.each([0, 90])("dan la página entera, con el mismo dibujo en el solape (girada %i°)", async (rotate) => {
    const res = await run([await grid(rotate)], { orientacion: rotate ? "horizontal" : "vertical" });
    expect(res.outputs[0].name).toBe("mapa-poster.pdf");
    const rows = (await PDFDocument.load(res.outputs[0].bytes)).getPageCount() / 2;
    const { W, H, clash, at } = await glue(res.outputs[0].bytes, 2, rows);
    // Solo los píxeles del borde entre dos cuadros pueden diferir por el suavizado.
    expect(clash).toBeLessThan(W * H * 0.002);
    const [cols, lines] = rotate ? [6, 4] : [4, 6];
    const width = W;
    const height = (W * lines) / cols;
    const top = (H - height) / 2;
    for (let x = 0; x < cols; x += 1)
      for (let y = 0; y < lines; y += 1) {
        const got = at(Math.round(((x + 0.5) * width) / cols), Math.round(top + ((y + 0.5) * height) / lines));
        // En la página sin girar, la fila de abajo es la primera; girada 90°, la columna de la izquierda es la de abajo.
        const [gx, gy] = rotate ? [y, x] : [x, 5 - y];
        const want = [0.1 + gx * 0.2, 0.1 + gy * 0.15, 0.5].map((v) => v * 255);
        expect(
          got.every((v, c) => Math.abs(v - want[c]) <= 3),
          `${x},${y}: ${got} ≠ ${want}`,
        ).toBe(true);
      }
  });

  it("las marcas y el número van en el borde, y sin borde no salen", async () => {
    const text = async (o: Partial<PosterOptions>) => {
      const res = await run([await grid()], { orientacion: "vertical", ...o });
      const reader = await nodeRenderer.open(res.outputs[0].bytes);
      const pages = Array.from({ length: reader.pageCount }, (_, i) =>
        reader
          .text(i)
          .map((c) => c.ch)
          .join(""),
      );
      reader.close();
      return pages;
    };
    expect((await text({}))[1]).toContain("Fila 1, hoja 2");
    expect((await text({ marcas: false })).join("")).toBe("");
    expect((await text({ margen: 0 })).join("")).toBe("");
  });

  it("una foto también, el PDF pide no ajustar al papel y la nota dice lo que mide", async () => {
    const codec = nodeCodec();
    const px = { width: 80, height: 40, data: new Uint8ClampedArray(80 * 40 * 4).fill(200) };
    const img = await codec.fromRgba!(px);
    const bytes = await codec.encode(img, { width: 80, height: 40, format: "png", quality: 1 });
    const res = await run([{ name: "foto.png", bytes }], { medida: "ancho", ancho_cm: 40 });
    const doc = await PDFDocument.load(res.outputs[0].bytes);
    expect(doc.getPageCount()).toBe(3); // tres verticales; tumbadas harían falta cuatro
    expect(doc.catalog.getViewerPreferences()?.dict.get(PDFName.of("PrintScaling"))).toEqual(PDFName.of("None"));
    expect(res.notes[0]).toMatch(/^El póster mide 40 × 20 cm: \d hojas? de ancho por \d de alto\.$/);
  });
});
