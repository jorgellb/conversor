// dividir-imagen (D-462): las partes, puestas juntas, son la foto; nada se pierde, se repite ni se sale.
import { unzipSync } from "fflate";
import { GIFEncoder } from "gifenc";
import { describe, expect, it } from "vitest";

import type { DividirImagenOptions } from "../src/dividirimagen";
import { frames, readGif } from "../src/gif";
import { runClientTool } from "../src/index";
import { rgba, type Rgba } from "../src/rasters";
import { splitCount, splitCuts } from "../src/splitgeometry";
import { nodeCodec, readImage } from "./image-node";

const OPTIONS: DividirImagenOptions = {
  modo: "partes",
  columnas: 3,
  filas: 3,
  proporcion: "libre",
  ancho: 256,
  alto: 256,
  formato: "mismo",
  calidad: 92,
};

/** Cada píxel dice dónde está: rojo la columna, verde la fila. */
function map(width: number, height: number): Rgba {
  const px = rgba(width, height);
  for (let y = 0; y < height; y += 1)
    for (let x = 0; x < width; x += 1) px.data.set([x, y, 200, 255], (y * width + x) * 4);
  return px;
}
const png = async (width: number, height: number, name = "foto.png") => {
  const codec = nodeCodec();
  const img = await codec.fromRgba!(map(width, height));
  return { name, bytes: await codec.encode(img, { width, height, format: "png", quality: 1 }) };
};
const run = (files: { name: string; bytes: Uint8Array }[], options: Partial<DividirImagenOptions> = {}) =>
  runClientTool("dividir-imagen", files, { ...OPTIONS, ...options }, { codec: nodeCodec() });

describe("por dónde se corta", () => {
  it.each([
    [100, 50, 3, 2],
    [7, 5, 4, 5],
    [4001, 2999, 7, 6],
  ])("%i × %i en %i × %i: toda la foto, en partes que difieren como mucho en un píxel", (width, height, cols, rows) => {
    const { xs, ys } = splitCuts({ width, height }, { ...OPTIONS, columnas: cols, filas: rows });
    for (const [cuts, total, parts] of [
      [xs, width, cols],
      [ys, height, rows],
    ] as const) {
      expect([cuts[0], cuts.at(-1), cuts.length]).toEqual([0, total, parts + 1]);
      const sizes = cuts.slice(1).map((c, i) => c - cuts[i]);
      expect(Math.max(...sizes) - Math.min(...sizes)).toBeLessThanOrEqual(1);
      expect(Math.min(...sizes)).toBeGreaterThan(0);
    }
  });
  it.each([
    ["1:1", 4000, 3000, 3, 3, 1000, 1000],
    ["3:4", 4000, 3000, 3, 3, 750, 1000],
    ["4:5", 3000, 1000, 3, 1, 800, 1000],
    ["9:16", 100, 4000, 1, 4, 100, 178],
  ])(
    "%s en %i × %i: todas iguales, lo más grandes posible y centradas",
    (proporcion, width, height, columnas, filas, w, h) => {
      const { xs, ys } = splitCuts({ width, height }, { ...OPTIONS, proporcion, columnas, filas });
      expect(new Set(xs.slice(1).map((x, i) => x - xs[i]))).toEqual(new Set([w]));
      expect(new Set(ys.slice(1).map((y, i) => y - ys[i]))).toEqual(new Set([h]));
      expect(Math.abs(xs[0] - (width - xs.at(-1)!))).toBeLessThanOrEqual(1);
      expect(Math.abs(ys[0] - (height - ys.at(-1)!))).toBeLessThanOrEqual(1);
    },
  );
  it("de una medida: los trozos exactos y, al final, lo que quede", () => {
    expect(splitCuts({ width: 100, height: 64 }, { ...OPTIONS, modo: "medida", ancho: 32, alto: 32 })).toEqual({
      xs: [0, 32, 64, 96, 100],
      ys: [0, 32, 64],
    });
  });
  it("más partes que píxeles: una por píxel", () => {
    expect(splitCount(splitCuts({ width: 2, height: 1 }, { ...OPTIONS, columnas: 50, filas: 50 }))).toBe(2);
  });
});

describe("las partes", () => {
  it("juntas dan la foto, píxel a píxel", async () => {
    const res = await run([await png(100, 50)], { filas: 2 });
    expect(res.outputs.map((o) => o.name)).toEqual([
      ...["1-1", "1-2", "1-3", "2-1", "2-2", "2-3"].map((n) => `foto-${n}.png`),
      "foto-partes.zip",
    ]);
    expect(Object.keys(unzipSync(res.outputs.at(-1)!.bytes))).toHaveLength(6);
    const want = map(100, 50);
    let y = 0;
    for (const row of [0, 1]) {
      let x = 0;
      let height = 0;
      for (const col of [0, 1, 2]) {
        const part = await readImage(res.outputs[row * 3 + col].bytes);
        for (let i = 0; i < part.width * part.height; i += 1) {
          const at = ((y + Math.floor(i / part.width)) * 100 + x + (i % part.width)) * 4;
          expect(part.data.slice(i * 4, i * 4 + 4)).toEqual(want.data.slice(at, at + 4));
        }
        x += part.width;
        height = part.height;
      }
      expect(x).toBe(100);
      y += height;
    }
    expect(y).toBe(50);
  });
  it("en una tira llevan un número que se ordena bien, y muchas van solo en el ZIP", async () => {
    const strip = await run([await png(100, 10)], { columnas: 10, filas: 1 });
    expect(strip.outputs.slice(0, 10).map((o) => o.name)).toEqual(
      Array.from({ length: 10 }, (_, i) => `foto-${String(i + 1).padStart(2, "0")}.png`),
    );
    const many = await run([await png(40, 40)], { modo: "medida", ancho: 10, alto: 10 });
    expect(many.outputs.map((o) => o.name)).toEqual(["foto-partes.zip"]);
    expect(Object.keys(unzipSync(many.outputs[0].bytes)).slice(0, 2)).toEqual(["foto-1-1.png", "foto-1-2.png"]);
  });
  it("varias fotos en un solo ZIP, y en JPG si se pide", async () => {
    const res = await run([await png(20, 10, "a.png"), await png(20, 10, "b.png")], {
      columnas: 2,
      filas: 1,
      formato: "jpg",
    });
    expect(res.outputs.map((o) => o.name)).toEqual([
      "a-1.jpg",
      "a-2.jpg",
      "b-1.jpg",
      "b-2.jpg",
      "imagenes-divididas.zip",
    ]);
  });
  it("una animación se divide entera: cada parte, con todos sus fotogramas y sus tiempos", async () => {
    const [W, H] = [30, 12];
    const gif = GIFEncoder();
    const palette = [
      [255, 0, 0],
      [0, 255, 0],
      [0, 0, 255],
      [255, 255, 0],
    ];
    for (const n of [0, 1, 2])
      gif.writeFrame(
        Uint8Array.from({ length: W * H }, (_, i) => (Math.floor((i % W) / 5) + Math.floor(i / W / 4) + n) % 4),
        W,
        H,
        { palette, delay: 40 + n * 30 },
      );
    gif.finish();
    const res = await run([{ name: "a.gif", bytes: gif.bytes() }], { columnas: 2, filas: 1 });
    expect(res.outputs.map((o) => o.name)).toEqual(["a-1.gif", "a-2.gif", "a-partes.zip"]);
    const film = (bytes: Uint8Array) =>
      Array.from(frames(bytes, readGif(bytes)), (f) => ({ pixels: f.pixels.slice(), delay: f.delay }));
    const [whole, left, right] = [gif.bytes(), res.outputs[0].bytes, res.outputs[1].bytes].map(film);
    expect([left.length, right.length]).toEqual([3, 3]);
    for (const [n, { pixels, delay }] of whole.entries()) {
      expect([left[n].delay, right[n].delay]).toEqual([delay, delay]);
      const glued = Uint32Array.from({ length: W * H }, (_, i) => {
        const [x, y] = [i % W, Math.floor(i / W)];
        return x < 15 ? left[n].pixels[y * 15 + x] : right[n].pixels[y * 15 + x - 15];
      });
      expect(glued).toEqual(pixels);
    }
  });
  it("lo que no divide nada o se pasa, se dice", async () => {
    const file = await png(60, 60);
    await expect(run([file], { columnas: 1, filas: 1 })).rejects.toThrow("split_one");
    await expect(run([file], { modo: "medida" })).rejects.toThrow("split_one");
    await expect(run([file], { modo: "medida", ancho: 1, alto: 1 })).rejects.toThrow("split_many:3600>1000");
  });
});
