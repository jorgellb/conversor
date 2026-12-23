// Los TIFF que hacen Photoshop, los escáneres y las imprentas, con sus colores (D-375).
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { runClientTool } from "../src/index";
import type { Rgba } from "../src/rasters";
import { tiffPage, tiffPages } from "../src/tiff";
import { nodeCodec, readImage } from "./image-node";
import { nodeRenderer } from "./pdfium-node";
import { nodeWasm } from "./wasm-node";

const read = (path: string) => new Uint8Array(readFileSync(new URL(path, import.meta.url)));
const SWAPPED = read("./fixtures/rojo-por-verde.icc");
const FOGRA = read("../../../infra/icc/FOGRA39L_coated.icc");

type Tags = Record<number, number[] | Uint8Array>;

/** Un TIFF sin comprimir. `strips`: los datos de cada tira (o plano). */
function tiff(width: number, height: number, tags: Tags, strips: Uint8Array[], big = false): Uint8Array {
  const all: Tags = {
    256: [width],
    257: [height],
    259: [1],
    278: [height],
    279: strips.map((s) => s.length),
    273: [],
    ...tags,
  };
  const bytesOf = (v: number[] | Uint8Array) => (v instanceof Uint8Array ? v.length : v.length * 4);
  const keys = Object.keys({ ...all }).map(Number);
  let at = 8 + 2 + keys.length * 12 + 4;
  const where: Record<number, number> = {};
  for (const k of keys) {
    const size = k === 273 ? strips.length * 4 : bytesOf(all[k]);
    if (size > 4) {
      where[k] = at;
      at += size + (size % 2);
    }
  }
  all[273] = strips.map((s) => {
    const from = at;
    at += s.length + (s.length % 2);
    return from;
  });
  const out = new Uint8Array(at);
  const view = new DataView(out.buffer);
  out.set(big ? [0x4d, 0x4d] : [0x49, 0x49]);
  view.setUint16(2, 42, !big);
  view.setUint32(4, 8, !big);
  view.setUint16(8, keys.length, !big);
  keys.forEach((k, i) => {
    const [value, e] = [all[k], 10 + i * 12];
    view.setUint16(e, k, !big);
    view.setUint16(e + 2, value instanceof Uint8Array ? 7 : 4, !big);
    view.setUint32(e + 4, value.length, !big);
    const to = where[k] ?? e + 8;
    if (where[k]) view.setUint32(e + 8, to, !big);
    if (value instanceof Uint8Array) out.set(value, to);
    else value.forEach((v, j) => view.setUint32(to + j * 4, v, !big));
  });
  strips.forEach((s, i) => out.set(s, (all[273] as number[])[i]));
  return out;
}

async function decode(bytes: Uint8Array): Promise<number[][]> {
  const { buffer, pages } = tiffPages(bytes);
  const img: Rgba = await tiffPage(buffer, pages[0], nodeRenderer);
  return Array.from({ length: img.width * img.height }, (_, i) => Array.from(img.data.subarray(i * 4, i * 4 + 4)));
}

/** La mayor diferencia en un canal, o infinito si no hay los mismos píxeles. */
const gap = (a: number[][], b: number[][]) =>
  a.length === b.length ? Math.max(...a.flatMap((p, i) => p.map((v, k) => Math.abs(v - b[i][k])))) : Infinity;

const RGB = [
  [200, 50, 40],
  [40, 160, 70],
  [30, 60, 200],
  [128, 128, 128],
];
const solid = (rows: number[][]) => rows.map((p) => [...p, 255]);
const flat = (rows: number[][]) => Uint8Array.from(rows.flat());
const wide = (bytes: Uint8Array, big: boolean) => Uint8Array.from([...bytes].flatMap((v) => (big ? [v, 7] : [7, v])));

describe("muestras de un TIFF", () => {
  it("RGB de 8 y de 16 bits, en los dos órdenes de bytes", async () => {
    expect(
      gap(await decode(tiff(4, 1, { 258: [8, 8, 8], 262: [2], 277: [3] }, [flat(RGB)])), solid(RGB)),
    ).toBeLessThanOrEqual(1);
    for (const big of [false, true]) {
      const bytes = tiff(4, 1, { 258: [16, 16, 16], 262: [2], 277: [3] }, [wide(flat(RGB), big)], big);
      expect(gap(await decode(bytes), solid(RGB))).toBeLessThanOrEqual(1);
    }
  });

  it("un plano por canal", async () => {
    const planes = [0, 1, 2].map((k) => Uint8Array.from(RGB.map((p) => p[k])));
    expect(
      gap(await decode(tiff(4, 1, { 258: [8, 8, 8], 262: [2], 277: [3], 284: [2] }, planes)), solid(RGB)),
    ).toBeLessThanOrEqual(1);
  });

  it("gris de 2 y 4 bits, y el blanco como cero", async () => {
    const gray = (values: number[]) => values.map((v) => [v, v, v, 255]);
    expect(
      gap(
        await decode(tiff(4, 1, { 258: [2], 262: [1], 277: [1] }, [new Uint8Array([0b00011011])])),
        gray([0, 85, 170, 255]),
      ),
    ).toBeLessThanOrEqual(1);
    expect(
      gap(
        await decode(tiff(4, 1, { 258: [4], 262: [1], 277: [1] }, [new Uint8Array([0x05, 0xaf])])),
        gray([0, 85, 170, 255]),
      ),
    ).toBeLessThanOrEqual(1);
    expect(
      gap(
        await decode(tiff(3, 1, { 258: [8], 262: [0], 277: [1] }, [new Uint8Array([0, 55, 255])])),
        gray([255, 200, 0]),
      ),
    ).toBeLessThanOrEqual(1);
  });

  it("transparencia normal, premultiplicada y en gris; los canales extra de Photoshop no lo son", async () => {
    const alpha = [255, 128, 51, 0];
    const four = (rows: number[][], a: number[]) => flat(rows.map((p, i) => [...p, a[i]]));
    const tags = (extra: number[]): Tags => {
      const base: Tags = { 258: [8, 8, 8, 8], 262: [2], 277: [4] };
      if (extra.length) base[338] = extra;
      return base;
    };
    const wanted = RGB.map((p, i) => [...p, alpha[i]]);
    expect(gap(await decode(tiff(4, 1, tags([2]), [four(RGB, alpha)])), wanted)).toBeLessThanOrEqual(1);
    const premultiplied = RGB.map((p, i) => p.map((v) => Math.round((v * alpha[i]) / 255)));
    const [first, second, third] = await decode(tiff(4, 1, tags([1]), [four(premultiplied, alpha)]));
    expect(gap([first, second, third], wanted.slice(0, 3))).toBeLessThanOrEqual(3);
    expect(gap(await decode(tiff(4, 1, tags([0]), [four(RGB, [0, 0, 0, 0])])), solid(RGB))).toBeLessThanOrEqual(1);
    expect(gap(await decode(tiff(4, 1, tags([]), [four(RGB, [0, 0, 0, 0])])), solid(RGB))).toBeLessThanOrEqual(1);
    const pair = new Uint8Array([10, 255, 90, 128]);
    const gray = tiff(2, 1, { 258: [8, 8], 262: [1], 277: [2], 338: [2] }, [pair]);
    expect(
      gap(await decode(gray), [
        [10, 10, 10, 255],
        [90, 90, 90, 128],
      ]),
    ).toBeLessThanOrEqual(1);
  });

  it("Lab con signo y con desplazamiento", async () => {
    // Los cuatro colores de RGB en Lab D50, calculados con LittleCMS.
    const lab = [
      [117, 59, 43],
      [148, 208, 37],
      [81, 33, 179],
      [137, 0, 0],
    ];
    expect(
      gap(await decode(tiff(4, 1, { 258: [8, 8, 8], 262: [8], 277: [3] }, [flat(lab)])), solid(RGB)),
    ).toBeLessThanOrEqual(3);
    const shifted = lab.map(([l, a, b]) => [l, a ^ 128, b ^ 128]);
    expect(
      gap(await decode(tiff(4, 1, { 258: [8, 8, 8], 262: [9], 277: [3] }, [flat(shifted)])), solid(RGB)),
    ).toBeLessThanOrEqual(3);
  });
});

describe("CMYK y perfiles", () => {
  const INKS = [
    [0, 0, 0, 0],
    [255, 0, 0, 0],
    [0, 255, 0, 0],
    [0, 0, 255, 0],
    [0, 0, 0, 255],
    [120, 60, 30, 20],
  ];
  const tags = { 258: [8, 8, 8, 8], 262: [5], 277: [4] };

  it("CMYK con el perfil de imprenta: los colores de LittleCMS", async () => {
    // LittleCMS, colorimétrico relativo con compensación de punto negro.
    const wanted = solid([
      [255, 255, 255],
      [0, 159, 227],
      [230, 0, 126],
      [255, 237, 0],
      [31, 31, 29],
      [139, 168, 194],
    ]);
    expect(gap(await decode(tiff(6, 1, { ...tags, 34675: FOGRA }, [flat(INKS)])), wanted)).toBeLessThanOrEqual(3);
    const planes = [0, 1, 2, 3].map((k) => Uint8Array.from(INKS.map((p) => p[k])));
    expect(gap(await decode(tiff(6, 1, { ...tags, 284: [2], 34675: FOGRA }, planes)), wanted)).toBeLessThanOrEqual(3);
  });

  it("CMYK sin perfil, también con JPEG dentro: ni en negativo ni un error", async () => {
    const [white, cyan, magenta, yellow, black] = await decode(tiff(6, 1, tags, [flat(INKS)]));
    expect(Math.min(...white)).toBe(255);
    expect(Math.max(...black.slice(0, 3))).toBeLessThan(60);
    const blocks = await decode(read("./fixtures/cmyk-jpeg.tif"));
    expect(
      gap(
        [blocks[8 * 32 + 8], blocks[8 * 32 + 24], blocks[24 * 32 + 8], blocks[24 * 32 + 24]],
        [cyan, magenta, yellow, white],
      ),
    ).toBeLessThanOrEqual(6);
  });

  it("RGB y gris con JPEG dentro", async () => {
    const gray = await decode(read("./fixtures/gris-jpeg.tif"));
    expect(
      gap(
        [gray[8 * 32 + 8], gray[24 * 32 + 24]],
        [
          [255, 255, 255, 255],
          [0, 0, 0, 255],
        ],
      ),
    ).toBeLessThanOrEqual(3);
  });

  it("RGB con su perfil", async () => {
    const swapped = RGB.map(([r, g, b]) => [g, r, b, 255]);
    expect(
      gap(await decode(tiff(4, 1, { 258: [8, 8, 8], 262: [2], 277: [3], 34675: SWAPPED }, [flat(RGB)])), swapped),
    ).toBeLessThanOrEqual(5);
  });
});

it("tiff-a-jpg con un CMYK de imprenta termina y no sale en negro", async () => {
  const bytes = tiff(2, 2, { 258: [8, 8, 8, 8], 262: [5], 277: [4], 34675: FOGRA }, [new Uint8Array(16)]);
  const env = { codec: nodeCodec(), wasm: nodeWasm, renderer: nodeRenderer };
  const res = await runClientTool(
    "tiff-a-jpg",
    [{ name: "folleto.tif", bytes }],
    { calidad: 90, fondo: "#ffffff" },
    env,
  );
  expect(Math.min(...(await readImage(res.outputs[0].bytes)).data)).toBeGreaterThan(245);
});

it("una compresión que no se sabe leer lo dice, en vez de dar una imagen en negro", async () => {
  const bytes = tiff(4, 1, { 258: [8, 8, 8], 259: [50000], 262: [2], 277: [3] }, [flat(RGB)]);
  await expect(decode(bytes)).rejects.toMatchObject({ code: "UNSUPPORTED_FORMAT" });
});
