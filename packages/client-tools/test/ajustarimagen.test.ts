// ajustar-imagen (D-457): qué hace cada ajuste con los colores, y que ni la transparencia ni las medidas cambian.
import { GIFEncoder } from "gifenc";
import { describe, expect, it } from "vitest";

import { adjust, count, curve, levelsOf, type Look } from "../src/ajustarimagen";
import { frames, readGif } from "../src/gif";
import { runClientTool } from "../src/index";
import { rgba } from "../src/rasters";
import { nodeCodec, readImage } from "./image-node";

const NONE: Look = { efecto: "ninguno", brillo: 0, contraste: 0, saturacion: 0 };
const OPTIONS = { ...NONE, automatico: false, formato: "mismo", calidad: 92 };
const run = (files: { name: string; bytes: Uint8Array }[], options: object) =>
  runClientTool("ajustar-imagen", files, { ...OPTIONS, ...options }, { codec: nodeCodec() });
const one = (color: number[], o: Partial<Look>) => {
  const px = new Uint8ClampedArray([...color, 255]);
  adjust(px, { ...NONE, ...o });
  return [...px.slice(0, 3)];
};
async function png(width: number, height: number, at: (x: number, y: number) => number[], name = "foto.png") {
  const px = rgba(width, height);
  for (let i = 0; i < width * height; i += 1) px.data.set(at(i % width, Math.floor(i / width)), i * 4);
  const codec = nodeCodec();
  const img = await codec.fromRgba!(px);
  return { name, bytes: await codec.encode(img, { width, height, format: "png", quality: 1 }) };
}

describe("cada ajuste", () => {
  it("sin nada que cambiar, los colores quedan tal cual", () => {
    for (const color of [
      [0, 0, 0],
      [255, 255, 255],
      [12, 200, 97],
    ])
      expect(one(color, {})).toEqual(color);
  });
  it("el brillo mueve los tonos medios y deja el negro y el blanco donde están", () => {
    for (const brillo of [-100, -30, 30, 100]) {
      const table = curve({ brillo, contraste: 0 });
      expect([table[0], table[255]]).toEqual([0, 255]);
      expect(Math.sign(table[100] - 100)).toBe(Math.sign(brillo));
      for (let v = 1; v < 256; v += 1) expect(table[v]).toBeGreaterThanOrEqual(table[v - 1]);
    }
  });
  it("el contraste separa o junta los tonos alrededor del gris medio", () => {
    expect(one([64, 128, 192], { contraste: 50 })[0]).toBeLessThan(10);
    expect(one([64, 128, 192], { contraste: 50 })[2]).toBeGreaterThan(245);
    const soft = one([0, 128, 255], { contraste: -100 });
    expect(soft[2] - soft[0]).toBeLessThan(40);
    expect(Math.abs(soft[1] - 128)).toBeLessThanOrEqual(1);
  });
  it("blanco y negro, sepia, negativo y la intensidad del color", () => {
    expect(one([255, 0, 0], { efecto: "blanco-negro" })).toEqual([76, 76, 76]);
    expect(one([200, 100, 50], { saturacion: -100 })).toEqual(one([200, 100, 50], { efecto: "blanco-negro" }));
    const [r, g, b] = one([120, 120, 120], { efecto: "sepia" });
    expect(r > g && g > b).toBe(true);
    expect(one([10, 200, 255], { efecto: "negativo" })).toEqual([245, 55, 0]);
    const vivid = one([150, 100, 100], { saturacion: 100 });
    expect(vivid[0] - vivid[1]).toBeGreaterThan(90);
  });
});

describe("los niveles automáticos", () => {
  const flat = (values: number[]) => new Uint8ClampedArray(values.flatMap((v) => [v, v, v, 255]));
  it("van de lo más oscuro a lo más claro, sin contar un reflejo suelto", () => {
    const values = Array.from({ length: 2000 }, (_, i) => 80 + (i % 101));
    values[0] = 255;
    values[1] = 0;
    expect(levelsOf(count(flat(values)))).toEqual([80, 180]);
  });
  it("una foto casi lisa no se estira del todo: saldría solo el ruido", () => {
    for (const v of [2, 128, 253]) {
      const [low, high] = levelsOf(count(flat(Array.from({ length: 500 }, (_, i) => v + (i % 3)))));
      expect(high - low).toBe(64);
      expect(low).toBeGreaterThanOrEqual(0);
      expect(high).toBeLessThanOrEqual(255);
    }
    expect(levelsOf(new Uint32Array(256))).toEqual([0, 255]);
  });
});

describe("los archivos", () => {
  it("mismas medidas, transparencia intacta, y varias en un ZIP", async () => {
    const file = await png(40, 30, (x) => [200, 40, 40, x < 20 ? 0 : 255]);
    const res = await run([file, { ...file, name: "otra.png" }], { efecto: "blanco-negro" });
    expect(res.outputs.map((o) => o.name)).toEqual([
      "foto-ajustada.png",
      "otra-ajustada.png",
      "imagenes-ajustadas.zip",
    ]);
    const px = await readImage(res.outputs[0].bytes);
    expect([px.width, px.height, px.data[3]]).toEqual([40, 30, 0]);
    expect([...px.data.slice(39 * 4, 40 * 4)]).toEqual([88, 88, 88, 255]);
  });
  it("una foto apagada llega al negro y al blanco", async () => {
    const res = await run([await png(101, 10, (x) => [90 + (x >> 1), 90 + (x >> 1), 90 + (x >> 1), 255])], {
      automatico: true,
    });
    // De 90 a 140 hay 50 tonos: menos de los 64 que como poco se toman.
    const px = await readImage(res.outputs[0].bytes);
    expect(px.data[0]).toBeLessThan(40);
    expect(px.data[100 * 4]).toBeGreaterThan(215);
  });
  it("sin ningún cambio lo dice", async () => {
    await expect(run([await png(4, 4, () => [1, 2, 3, 255])], {})).rejects.toMatchObject({ message: "adjust_none" });
  });
  it("un GIF animado se ajusta entero y con los mismos niveles en todos los fotogramas", async () => {
    const gif = GIFEncoder();
    const palette = [
      [100, 100, 100],
      [140, 140, 140],
      [180, 180, 180],
    ];
    // El primero no tiene el tono claro: medido aparte, el gris medio saldría blanco.
    for (const most of [1, 2])
      gif.writeFrame(
        Uint8Array.from({ length: 200 }, (_, i) => Math.min(most, Math.floor(i / 67))),
        20,
        10,
        {
          palette,
          delay: 100,
          repeat: 0,
        },
      );
    gif.finish();
    const res = await run([{ name: "a.gif", bytes: gif.bytes() }], { automatico: true });
    const out = res.outputs[0].bytes;
    const shown = Array.from(frames(out, readGif(out)), (f) => [...new Set(f.pixels)].map((v) => v & 255));
    expect(shown[0].map((v) => Math.round(v / 10))).toEqual([0, 13]);
    expect(shown[1].map((v) => Math.round(v / 10))).toEqual([0, 13, 26]);
  });
});
