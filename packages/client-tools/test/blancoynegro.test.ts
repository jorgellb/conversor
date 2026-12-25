import { unzlibSync } from "fflate";
import { describe, expect, it } from "vitest";

import { encodeBits, pageBits, type Plane } from "../src/blancoynegro";
import { runClientTool, type PdfRenderer, type Raster } from "../src/index";

const DPI = 150;
const W = 900;
const H = 1200;

/** Página con renglones de «letras» (trazos de 3 px con el borde suavizado) hasta la mitad. */
function page(paint: (x: number, y: number, ink: number) => number): Raster {
  const data = new Uint8ClampedArray(W * H * 4).fill(255);
  for (let y = 0; y < H; y += 1)
    for (let x = 0; x < W; x += 1) {
      const letter = y > 80 && y < 600 && x > 80 && x < W - 80 && y % 40 < 22;
      const ink = letter ? [0.5, 1, 1, 0.5, 0, 0, 0, 0, 0][x % 9] : 0;
      data.fill(paint(x, y, ink), (y * W + x) * 4, (y * W + x) * 4 + 3);
    }
  return { width: W, height: H, data };
}
const clean = () => page((_x, _y, ink) => 255 - 235 * ink);
/** Ruido que se repite siempre igual. */
const noise = (x: number, y: number) => ((Math.sin(x * 12.9898 + y * 78.233) * 43758.5453) % 1) * 5;
const black = (img: Plane, top = 0, bottom = H) => {
  const part = img.data.subarray(top * W, bottom * W);
  return part.reduce((n, v) => n + (v ? 0 : 1), 0) / part.length;
};

describe("blanco y negro puro (D-439)", () => {
  it("las letras salen con un corte limpio y la foto con puntos de sus mismos tonos", () => {
    const photo = (x: number, y: number) => 128 + 90 * Math.sin(x / 60) * Math.cos(y / 75) + noise(x, y);
    const inPhoto = (x: number, y: number) => x >= 150 && x < 750 && y >= 700 && y < 1100;
    const img = page((x, y, ink) => (inPhoto(x, y) ? photo(x, y) : 255 - 235 * ink));
    const bits = pageBits(img, DPI);
    const text = pageBits(clean(), DPI);
    expect(Buffer.compare(bits.data.subarray(0, 650 * W), text.data.subarray(0, 650 * W))).toBe(0);
    expect(text.data.every((v, p) => v === (img.data[p * 4] > 160 || p >= 650 * W ? 255 : 0))).toBe(true);
    let off = 0;
    for (let by = 700; by < 1100; by += 50)
      for (let bx = 150; bx < 750; bx += 50) {
        let [seen, real] = [0, 0];
        for (let y = by; y < by + 50; y += 1)
          for (let x = bx; x < bx + 50; x += 1) {
            seen += bits.data[y * W + x];
            real += img.data[(y * W + x) * 4];
          }
        off += Math.abs(seen - real) / 2500;
      }
    expect(off / 96).toBeLessThan(12);
  });

  it.each([
    ["papel gris", 0],
    ["una sombra en una esquina", 60],
    ["una foto hecha con el móvil", 110],
  ])("%s pasa a blanco", (_, dark) => {
    const scan = page((x, y, ink) => {
      const light = 215 - dark * (x / W) * (0.3 + (0.7 * y) / H);
      return light - (light - 30) * ink + noise(x, y);
    });
    const bits = pageBits(scan, DPI);
    expect(black(bits, 650)).toBeLessThan(0.0005);
    expect(Math.abs(black(bits) - black(pageBits(clean(), DPI)))).toBeLessThan(0.03);
  });

  it("las letras blancas sobre un color no se borran y un sombreado liso no se llena de puntos", () => {
    const slide = pageBits(
      page((_x, _y, ink) => 125 + 130 * ink),
      DPI,
    );
    expect(black(slide, 650)).toBe(1);
    expect(1 - black(slide)).toBeGreaterThan(0.01);
    const shaded = pageBits(
      page((_x, y, ink) => (y > 700 && y < 900 ? 200 : 255 - 235 * ink)),
      DPI,
    );
    expect(black(shaded, 650)).toBe(0);
    expect(pageBits({ width: 3, height: 2, data: new Uint8ClampedArray(24) }, 72).data.length).toBe(6);
  });

  it("el PNG es de un bit por punto", () => {
    const png = encodeBits({
      width: 10,
      height: 2,
      data: Uint8Array.from({ length: 20 }, (_, p) => (p % 3 ? 255 : 0)),
    });
    const view = new DataView(png.buffer);
    expect([view.getUint32(16), view.getUint32(20), png[24], png[25]]).toEqual([10, 2, 1, 0]);
    const size = view.getUint32(33);
    const raw = unzlibSync(png.subarray(41, 41 + size));
    expect(Array.from(raw)).toEqual([0, 0b01101101, 0b10000000, 0, 0b11011011, 0b01000000]);
  });
});

describe("resolución de pdf-a-png", () => {
  const run = async ({ slug = "pdf-a-png", ...options }: Record<string, unknown>, pages = 1) => {
    const scales: number[] = [];
    const renderMaxPixels = pages > 9 ? 50_000_000 : 1_000_000;
    const renderer: PdfRenderer = {
      open: async () => ({
        pageCount: pages,
        pageSize: () => ({ width: 72, height: 144 }),
        render: async (_, scale) => {
          scales.push(Math.round(scale * 72));
          const [width, height] = [Math.round(72 * scale), Math.round(144 * scale)];
          return { width, height, data: new Uint8ClampedArray(width * height * 4).fill(255) };
        },
        close: () => {},
      }),
    };
    const res = await runClientTool(
      slug as "pdf-a-png",
      [{ name: "a.pdf", bytes: new TextEncoder().encode("%PDF-1.7") }],
      { paginas: "todas", salida: "una_por_pagina", organizacion: "todas_juntas", dpi: null, ...options } as never,
      { renderer, encoder: async (img) => Uint8Array.of(img.width >> 8, img.width & 255), renderMaxPixels },
    );
    return { scales, res };
  };

  it("sin elegirla, 300 ppp en blanco y negro y 144 en lo demás", async () => {
    expect((await run({ color: "color" })).scales).toEqual([144]);
    const { scales, res } = await run({ color: "bn" });
    expect(scales).toEqual([300]);
    const png = res.outputs[0].bytes;
    expect([png[1], new DataView(png.buffer, png.byteOffset).getUint32(16), png[24]]).toEqual([0x50, 300, 1]);
    expect((await run({ color: "bn", dpi: 100 })).scales).toEqual([100]);
  });

  it("una sola imagen que no cabe a 300 ppp se hace a 144", async () => {
    // Cada página son 300 × 600 px a 300 ppp: caben cinco en un megapíxel, y nueve no.
    expect(new Set((await run({ color: "bn", salida: "una_sola" }, 5)).scales)).toEqual(new Set([300]));
    expect(new Set((await run({ color: "bn", salida: "una_sola" }, 9)).scales)).toEqual(new Set([144]));
  });

  it("una tira más alta de lo que admite el formato se dice, y no sale cortada (D-440)", async () => {
    // 60 páginas de 288 px a 144 ppp: 17.280 px de alto.
    const tall = { salida: "una_sola", dpi: 144 };
    await expect(run({ ...tall, slug: "pdf-a-webp" }, 60)).rejects.toMatchObject({ message: "stack_side:17280>16383" });
    expect((await run({ ...tall, color: "color", slug: "pdf-a-jpg" }, 60)).scales).toHaveLength(60);
    await expect(run({ ...tall, color: "gris" }, 120)).rejects.toMatchObject({ message: "stack_side:34560>32767" });
    expect((await run({ ...tall, color: "bn" }, 120)).res.outputs).toHaveLength(1);
  });
});
