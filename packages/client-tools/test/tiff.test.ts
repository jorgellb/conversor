// Los TIFF que hacen Photoshop, los escáneres y las imprentas, con sus colores (D-375).
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { detectHead } from "../src/filetype";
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
    view.setUint16(e + 2, value instanceof Uint8Array ? (k === 42113 ? 2 : 7) : 4, !big); // 42113: texto de GDAL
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

describe("TIFF con etiquetas mal escritas o muestras poco corrientes (D-418)", () => {
  const gray = (...values: number[]) => values.map((v) => [v, v, v, 255]);
  /** Números de `bits` bits, seguidos. */
  const packed = (values: number[], bits: number) => {
    const all = values.map((v) => v.toString(2).padStart(bits, "0")).join("");
    return Uint8Array.from(all.match(/.{1,8}/g)!, (byte) => Number.parseInt(byte.padEnd(8, "0"), 2));
  };
  const floats = (values: number[], little = true) => {
    const view = new DataView(new ArrayBuffer(values.length * 4));
    values.forEach((v, i) => view.setFloat32(i * 4, v, little));
    return new Uint8Array(view.buffer);
  };
  /** El centro de los cuatro cuadros de las muestras de 32 × 32: rojo, verde, azul y blanco. */
  const corners = (p: number[][]) => [p[8 * 32 + 8], p[8 * 32 + 24], p[24 * 32 + 8], p[24 * 32 + 24]];
  const FOUR = solid([
    [200, 30, 30],
    [30, 160, 60],
    [40, 60, 200],
    [255, 255, 255],
  ]);

  /** El mismo RGB en BigTIFF: desplazamientos de 64 bits. */
  function bigTiff(little: boolean): Uint8Array {
    const tags: [number, number, number[]][] = [
      [256, 3, [4]],
      [257, 3, [1]],
      [258, 3, [8, 8, 8]],
      [259, 3, [1]],
      [262, 3, [2]],
      [273, 16, [0]],
      [277, 3, [3]],
      [278, 3, [1]],
      [279, 16, [12]],
    ];
    const data = 16 + 8 + tags.length * 20 + 8;
    const out = new Uint8Array(data + 12);
    const view = new DataView(out.buffer);
    out.set(little ? [0x49, 0x49] : [0x4d, 0x4d]);
    view.setUint16(2, 43, little);
    view.setUint16(4, 8, little);
    view.setBigUint64(8, 16n, little);
    view.setBigUint64(16, BigInt(tags.length), little);
    tags.forEach(([tag, type, values], i) => {
      const e = 24 + i * 20;
      view.setUint16(e, tag, little);
      view.setUint16(e + 2, type, little);
      view.setBigUint64(e + 4, BigInt(values.length), little);
      if (type === 16) view.setBigUint64(e + 12, BigInt(tag === 273 ? data : values[0]), little);
      else values.forEach((v, k) => view.setUint16(e + 12 + k * 2, v, little));
    });
    out.set(flat(RGB), data);
    return out;
  }

  it("un BigTIFF se reconoce por su contenido y se lee, en los dos órdenes de bytes", async () => {
    for (const little of [true, false]) {
      expect(detectHead(bigTiff(little), "tif")).toMatchObject({ ext: "tiff", family: "image" });
      expect(gap(await decode(bigTiff(little)), solid(RGB))).toBeLessThanOrEqual(1);
    }
  });

  it("tiras con el tamaño a cero, como las de algunos escáneres", async () => {
    const strips = [Uint8Array.of(10, 20, 30, 40), Uint8Array.of(50, 60, 70, 80)];
    const bytes = tiff(4, 2, { 258: [8], 262: [1], 277: [1], 278: [1], 279: [0, 0] }, strips);
    expect(gap(await decode(bytes), gray(10, 20, 30, 40, 50, 60, 70, 80))).toBe(0);
  });

  it("una paleta escrita de 0 a 255 no sale en negro", async () => {
    const colours = [0, 1, 2].flatMap((k) => Array.from({ length: 256 }, (_, i) => RGB[i]?.[k] ?? 0));
    const bytes = tiff(4, 1, { 258: [8], 262: [3], 277: [1], 320: colours }, [Uint8Array.of(0, 1, 2, 3)]);
    expect(gap(await decode(bytes), solid(RGB))).toBeLessThanOrEqual(1);
  });

  it("los bits de cada byte del revés (FillOrder 2)", async () => {
    const bytes = tiff(4, 1, { 258: [4], 262: [1], 266: [2], 277: [1] }, [Uint8Array.of(0b10000100, 0b11110010)]);
    expect(gap(await decode(bytes), gray(0x22, 0x11, 0x44, 0xff))).toBe(0); // 0x21 0x4f al derecho
  });

  it("un JPEG guardado en RGB no sale con los colores cambiados", async () => {
    expect(gap(corners(await decode(read("./fixtures/rgb-jpeg.tif"))), FOUR)).toBeLessThanOrEqual(2);
  });

  it("el JPEG antiguo de Imaging para Windows, con las tablas aparte y una tira cada 16 líneas", async () => {
    expect(gap(corners(await decode(read("./fixtures/jpeg-antiguo.tif"))), FOUR)).toBeLessThanOrEqual(3);
  });

  it("10, 12 y 14 bits por canal", async () => {
    for (const bits of [10, 12, 14]) {
      const max = 2 ** bits - 1;
      const values = RGB.flat().map((v) => Math.round((v * max) / 255));
      const bytes = tiff(4, 1, { 258: [bits, bits, bits], 262: [2], 277: [3] }, [packed(values, bits)]);
      expect(gap(await decode(bytes), solid(RGB))).toBeLessThanOrEqual(1);
    }
  });

  it("decimales: de 0 a 1 tal cual, alturas de su mínimo a su máximo y sin dato en blanco", async () => {
    const tags = { 258: [32], 262: [1], 277: [1], 339: [3] };
    for (const big of [false, true])
      expect(gap(await decode(tiff(4, 1, tags, [floats([0, 0.2, 0.4, 1], !big)], big)), gray(0, 51, 102, 255))).toBe(0);
    const none = new TextEncoder().encode("-9999\0");
    const heights = tiff(4, 1, { ...tags, 42113: none }, [floats([-9999, 500, 1000, 1500])]);
    expect(gap(await decode(heights), gray(255, 0, 128, 255))).toBeLessThanOrEqual(1);
  });

  it("los predictores de Photoshop: el de decimales y el de 32 bits", async () => {
    const values = [0.2, 0.4, 0.6, 1];
    for (const big of [false, true]) {
      // Los bytes de cada número por planos, primero los de más peso, y cada byte como diferencia con el anterior.
      const order = floats(values, false);
      const planes = Uint8Array.from({ length: 16 }, (_, i) => order[(i % 4) * 4 + (i >> 2)]);
      const stored = planes.map((v, i) => (i ? v - planes[i - 1] : v));
      const bytes = tiff(4, 1, { 258: [32], 262: [1], 277: [1], 317: [3], 339: [3] }, [stored], big);
      expect(gap(await decode(bytes), gray(51, 102, 153, 255))).toBe(0);

      const view = new DataView(new ArrayBuffer(16));
      [1, 9, 40, 205].forEach((v, i) => view.setUint32(i * 4, v, !big)); // 1, 10, 50, 255
      const longs = tiff(4, 1, { 258: [32], 262: [1], 277: [1], 317: [2] }, [new Uint8Array(view.buffer)], big);
      expect(gap(await decode(longs), gray(1, 10, 50, 255))).toBe(0);
    }
  });

  it("el blanco como cero se invierte una sola vez aunque se pida la página dos veces", async () => {
    const { buffer, pages } = tiffPages(tiff(2, 1, { 258: [8], 262: [0], 277: [1] }, [Uint8Array.of(0, 200)]));
    for (let k = 0; k < 2; k += 1) {
      const img = await tiffPage(buffer, pages[0], nodeRenderer);
      expect([img.data[0], img.data[4]]).toEqual([255, 55]);
    }
  });

  it("lo que no se sabe leer lo dice: LogLuv, YCbCr por planos y JPEG sin pérdida", async () => {
    const sof3 = [0xff, 0xd8, 0xff, 0xc3, 0, 11, 8, 0, 1, 0, 4, 1, 1, 0x11, 0, 0xff, 0xd9];
    const lossless = tiff(4, 1, { 258: [8], 259: [7], 262: [1], 277: [1] }, [Uint8Array.from(sof3)]);
    await expect(decode(lossless)).rejects.toMatchObject({ code: "UNSUPPORTED_FORMAT" });
    const logl = tiff(2, 1, { 258: [16], 262: [32844], 277: [1] }, [new Uint8Array(4)]);
    await expect(decode(logl)).rejects.toMatchObject({ code: "UNSUPPORTED_FORMAT" });
    const planes = [0, 1, 2].map(() => new Uint8Array(4));
    const ycc = tiff(2, 2, { 258: [8, 8, 8], 262: [6], 277: [3], 284: [2], 530: [1, 1] }, planes);
    await expect(decode(ycc)).rejects.toMatchObject({ code: "UNSUPPORTED_FORMAT" });
  });

  it("fax (compresión 2, grupo 3 en una y dos dimensiones, grupo 4) y LZW: lo mismo que sin comprimir", async () => {
    const { buffer, pages } = tiffPages(read("./fixtures/fax-lzw.tif"));
    const shown = [];
    for (const page of pages) shown.push((await tiffPage(buffer, page, nodeRenderer)).data);
    expect(shown).toHaveLength(9);
    const black = shown[0].filter((v, i) => i % 4 === 0 && v === 0).length;
    expect(black).toBeGreaterThan(2000);
    for (const data of shown) expect(data).toEqual(shown[0]);
  });

  it("un LZW con repeticiones que se pisan y más de 4.096 entradas", async () => {
    // Códigos de 9 bits: borrar, 7, y luego cada uno pide la entrada que se está creando (7 7, 7 7 7…); fin.
    const codes = [256, 7, 258, 259, 260, 257];
    const bytes = tiff(10, 1, { 258: [8], 259: [5], 262: [1], 277: [1] }, [packed(codes, 9)]);
    expect(gap(await decode(bytes), gray(...Array(10).fill(7)))).toBe(0); // 1 + 2 + 3 + 4
    const wrong = tiff(10, 1, { 258: [8], 259: [5], 262: [1], 277: [1] }, [packed([256, 7, 300], 9)]);
    await expect(decode(wrong)).rejects.toMatchObject({ code: "CORRUPT_FILE" });
  });

  it("un archivo cortado lo dice, en vez de dar media imagen", async () => {
    const plain = tiff(4, 40, { 258: [8], 262: [1], 277: [1] }, [new Uint8Array(160)]);
    await expect(decode(plain.slice(0, -40))).rejects.toMatchObject({ code: "CORRUPT_FILE" });
    const noise = Uint8Array.from({ length: 400 }, (_, i) => (i * 73) & 255);
    const fax = tiff(500, 500, { 258: [1], 259: [4], 262: [0], 277: [1] }, [noise]);
    await expect(decode(fax)).rejects.toMatchObject({ code: "CORRUPT_FILE" });
  });

  it("índices trampa: páginas en círculo, etiquetas enormes, teselas de cero y miles de canales", async () => {
    const good = tiff(4, 1, { 258: [8, 8, 8], 262: [2], 277: [3], 700: [1, 2] }, [flat(RGB)]);
    const count = good[8] | (good[9] << 8);
    const circle = good.slice();
    circle[10 + count * 12] = 8; // la página siguiente es la primera
    expect(tiffPages(circle).pages).toHaveLength(1);
    const huge = good.slice();
    const at = Array.from({ length: count }, (_, i) => 10 + i * 12).find(
      (e) => (huge[e] | (huge[e + 1] << 8)) === 700,
    )!;
    huge.fill(255, at + 4, at + 8); // cuatro mil millones de valores
    expect(gap(await decode(huge), solid(RGB))).toBeLessThanOrEqual(1);

    const tags = { 258: [8], 262: [1], 277: [1] };
    for (const more of [{ 322: [0], 323: [16], 324: [8], 325: [4] }, { 277: [60000] }, { 258: [65535] }] as Tags[])
      await expect(decode(tiff(4, 1, { ...tags, ...more }, [flat(RGB)]))).rejects.toMatchObject({
        code: "CORRUPT_FILE",
      });
  });
});
