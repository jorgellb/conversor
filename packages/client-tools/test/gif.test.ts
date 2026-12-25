import { GIFEncoder } from "gifenc";
import { describe, expect, it } from "vitest";

import { cleanGif, frames, readGif, rewriteGif } from "../src/gif";
import { exifOrientation, extractExif } from "../src/exif";
import { runClientTool, type Decoded, type ImageCodec } from "../src/index";
import type { Rgba } from "../src/rasters";
import { JPEG_40x20, JPEG_40x20_ROT6, WEBP_EXIF, b64 } from "./images.fixture";

const WIDTH = 64;
const HEIGHT = 48;
const PALETTE = [
  [0, 0, 0],
  [250, 250, 250],
  [200, 30, 40],
  [30, 60, 200],
  [240, 200, 20],
  // Dieciséis azules casi iguales, como el grano de un vídeo.
  ...Array.from({ length: 16 }, (_, i) => [30 + (i % 4), 60 + (i >> 2), 200 + (i % 3)]),
];
const GRAIN = 5;
const HOLE = 0;

interface Drawn {
  index: Uint8Array;
  delay: number;
  dispose?: number;
  transparent?: boolean;
}

function gifOf(list: Drawn[], repeat = 0, size: [number, number] = [WIDTH, HEIGHT]): Uint8Array {
  const gif = GIFEncoder();
  list.forEach(({ index, delay, dispose, transparent = true }, i) =>
    gif.writeFrame(index, ...size, {
      ...(i === 0 && { palette: PALETTE, repeat }),
      delay,
      dispose,
      transparent,
      transparentIndex: HOLE,
    }),
  );
  gif.finish();
  return gif.bytes();
}

/** Un cuadrado de color en (x, 10) sobre `back`. */
function square(x: number, color: number, back = HOLE): Uint8Array {
  const index = new Uint8Array(WIDTH * HEIGHT).fill(back);
  for (let j = 10; j < 30; j += 1) for (let i = x; i < x + 20; i += 1) index[j * WIDTH + i] = color;
  return index;
}

/** Lo que se ve en cada centésima de segundo, para comparar animaciones con distinto número de fotogramas. */
function film(bytes: Uint8Array): { pixels: Uint32Array; delay: number }[] {
  // El generador reutiliza su búfer: hay que copiar cada fotograma antes de pedir el siguiente.
  return Array.from(frames(bytes, readGif(bytes)), ({ pixels, delay }) => ({ pixels: pixels.slice(), delay }));
}

function shownAt(list: ReturnType<typeof film>, time: number): Uint32Array {
  let end = 0;
  for (const { pixels, delay } of list) {
    end += delay;
    if (time < end) return pixels;
  }
  throw new Error("fuera de la animación");
}

function expectSame(a: Uint8Array, b: Uint8Array): void {
  const [one, two] = [film(a), film(b)];
  const length = one.reduce((n, f) => n + f.delay, 0);
  expect(two.reduce((n, f) => n + f.delay, 0)).toBe(length);
  for (let t = 0; t < length; t += 1)
    if (Buffer.compare(Buffer.from(shownAt(one, t).buffer), Buffer.from(shownAt(two, t).buffer)) !== 0)
      throw new Error(`distinto en ${t}`);
}

/** Un códec que cambia de tamaño saltándose píxeles; «codifica» y decodifica como si fuera el navegador. */
const codec: ImageCodec = {
  decode: async () => ({ width: WIDTH, height: HEIGHT, source: null }),
  encode: async () => b64(JPEG_40x20),
  fromRgba: async (p) => ({ width: p.width, height: p.height, source: p }),
  rgba: async (img: Decoded, { width, height }) => {
    const from = img.source as Rgba;
    const data = new Uint8ClampedArray(width * height * 4);
    for (let y = 0; y < height; y += 1)
      for (let x = 0; x < width; x += 1) {
        const at = (Math.floor((y * from.height) / height) * from.width + Math.floor((x * from.width) / width)) * 4;
        data.set(from.data.subarray(at, at + 4), (y * width + x) * 4);
      }
    return { data, width, height };
  },
};
const COMPRESS = { calidad: 75, formato: "mismo", ancho_maximo: null, quitar_metadatos: true };
const RESIZE = { modo: "porcentaje", porcentaje: 50, ancho: 1, alto: 1, formato: "mismo", calidad: 90 };

describe("GIF animado", () => {
  it("con calidad 100 se ve igual, con lo que se borra, lo que vuelve y lo que no cambia", async () => {
    const moving = Array.from({ length: 10 }, (_, i) => ({ index: square(i * 4, 2 + (i % 3)), delay: 70, dispose: 2 }));
    const still = { index: square(0, 3), delay: 200, dispose: 1 };
    const over = { index: square(30, 4), delay: 100, dispose: 3 };
    for (const list of [moving, [still, still, over, still, over], [still, ...moving]]) {
      const source = gifOf(list);
      expectSame(source, await rewriteGif(source, { quality: 100 }));
    }
    const repeated = await rewriteGif(gifOf([still, still, still, over]), { quality: 100 });
    expect(readGif(repeated).blocks.map((b) => b.delay)).toEqual([60, 10]);
  });

  it("recortar-imagen: el mismo trozo de cada fotograma, con sus tiempos y sus colores (D-447)", async () => {
    const moving = Array.from({ length: 8 }, (_, i) => ({ index: square(i * 5, 2 + (i % 3)), delay: 70, dispose: 2 }));
    const source = gifOf(moving, 2);
    const options = {
      proporcion: "libre",
      izquierda: 12,
      superior: 6,
      ancho: 30,
      alto: 21,
      formato: "mismo",
      calidad: 92,
    };
    const res = await runClientTool("recortar-imagen", [{ name: "a.gif", bytes: source }], options, { codec });
    expect(res.outputs[0].name).toBe("a-recortada.gif");
    const out = readGif(res.outputs[0].bytes);
    expect(out).toMatchObject({ width: 30, height: 21, loops: 2 });
    const [before, after] = [film(source), film(res.outputs[0].bytes)];
    for (let t = 0; t < 8 * 7; t += 1) {
      const [big, small] = [shownAt(before, t), shownAt(after, t)];
      for (let y = 0; y < 21; y += 1)
        for (let x = 0; x < 30; x += 1) expect(small[y * 30 + x]).toBe(big[(y + 6) * WIDTH + x + 12]);
    }
  });

  it("guarda solo el trozo que cambia y conserva las repeticiones", async () => {
    const list = [0, 4].map((x) => ({ index: square(x, 2, 1), delay: 100, transparent: false }));
    const gif = readGif(await rewriteGif(gifOf(list, 3), { quality: 100 }));
    expect(gif.loops).toBe(3);
    expect(gif.blocks[1]).toMatchObject({ x: 0, y: 10, width: 24, height: 20 });
    expect(readGif(await rewriteGif(gifOf(list, -1), { quality: 100 })).loops).toBeNull();
  });

  it("con menos calidad pesa menos y el error no pasa de lo admitido, sin motas en lo liso", async () => {
    let seed = 7;
    const noise = () => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return seed / 2147483648;
    };
    // Media imagen con grano y media lisa.
    const grain = () =>
      Uint8Array.from({ length: WIDTH * HEIGHT }, (_, i) => (i % WIDTH < 32 ? GRAIN + Math.floor(noise() * 16) : 1));
    const source = gifOf(
      Array.from({ length: 6 }, () => ({ index: grain(), delay: 100, transparent: false })),
      0,
    );
    const exact = await rewriteGif(source, { quality: 100 });
    const light = await rewriteGif(source, { quality: 75 });
    expect(light.length).toBeLessThan(exact.length / 3);
    const [a, b] = [film(source), film(light)];
    const seen = shownAt(b, 0);
    a[0].pixels.forEach((color, i) => {
      if (i % WIDTH >= 33) expect(seen[i]).toBe(color);
      else expect(Math.abs((color & 255) - (seen[i] & 255))).toBeLessThan(23);
    });
  });

  it("256 colores justos salen casi exactos, y lo quieto no se va alejando de su color", async () => {
    const colors = Array.from({ length: 256 }, (_, i) => [i, (i * 7) % 256, (i * 13) % 256]);
    const gif = GIFEncoder();
    gif.writeFrame(
      Uint8Array.from({ length: WIDTH * HEIGHT }, (_, i) => i % 256),
      WIDTH,
      HEIGHT,
      { palette: colors },
    );
    gif.finish();
    const [a, b] = [film(gif.bytes()), film(await rewriteGif(gif.bytes(), { quality: 100 }))];
    const different = new Set([...a[0].pixels].filter((color, i) => color !== b[0].pixels[i]));
    expect(different.size).toBeLessThanOrEqual(1);

    // Cuarenta fotogramas: la mitad derecha, con grano, no cambia nunca.
    const grain = square(0, 1, 2).map((_, i) => GRAIN + ((i * 2654435761) >>> 28));
    const list = Array.from({ length: 40 }, (_, f) => {
      const index = grain.slice();
      for (let j = 0; j < HEIGHT; j += 1) for (let i = 0; i < 32; i += 1) index[j * WIDTH + i] = 1 + ((i + j + f) % 4);
      return { index, delay: 50, transparent: false };
    });
    const [source, light] = [film(gifOf(list)), film(await rewriteGif(gifOf(list), { quality: 30 }))];
    for (let i = 0; i < WIDTH * HEIGHT; i += 1)
      if (i % WIDTH >= 32) expect(shownAt(light, 190)[i]).toBe(shownAt(light, 0)[i]);
    expect(source).toHaveLength(40);
  });

  it("un tamaño imposible se dice antes de reservar memoria", async () => {
    const huge = gifOf([{ index: square(8, 3), delay: 0 }]);
    huge.set([0x50, 0xc3, 0x50, 0xc3], 6); // 50 000 × 50 000
    await expect(rewriteGif(huge, { quality: 75 })).rejects.toMatchObject({ message: "image_pixels:2500>25" });
  });

  it("lee los entrelazados y no se cuelga con uno cortado", async () => {
    const source = gifOf([{ index: square(8, 3), delay: 0 }]);
    const block = readGif(source).blocks[0];
    const rows = Array.from({ length: HEIGHT }, (_, y) => y);
    const order = [
      ...rows.filter((y) => y % 8 === 0),
      ...rows.filter((y) => y % 8 === 4),
      ...rows.filter((y) => y % 4 === 2),
      ...rows.filter((y) => y % 2 === 1),
    ];
    const index = square(8, 3);
    const mixed = Uint8Array.from(
      { length: index.length },
      (_, i) => index[order[Math.floor(i / WIDTH)] * WIDTH + (i % WIDTH)],
    );
    const woven = gifOf([{ index: mixed, delay: 0 }]);
    woven[readGif(woven).blocks[0].at - 1] |= 0x40;
    expect(film(woven)[0].pixels).toEqual(film(source)[0].pixels);
    const cut = source.slice(0, block.at + 20);
    expect(film(cut)).toHaveLength(1);
    expect(film(await rewriteGif(cut, { quality: 100 }))[0].pixels).toEqual(film(cut)[0].pixels);
    expect(() => readGif(source.slice(0, 20))).toThrow(expect.objectContaining({ code: "CORRUPT_FILE" }));
  });

  it("quita los comentarios sin tocar la animación", () => {
    const source = gifOf([
      { index: square(8, 3), delay: 50 },
      { index: square(12, 3), delay: 50 },
    ]);
    const at = readGif(source).blocks[0].at - 18; // delante del primer fotograma
    const note = Uint8Array.from([0x21, 0xfe, 5, ...Buffer.from("autor"), 0]);
    const signed = new Uint8Array([...source.slice(0, at), ...note, ...source.slice(at)]);
    expect(Buffer.from(cleanGif(signed)).includes("autor")).toBe(false);
    expectSame(source, cleanGif(signed));
    expect(readGif(cleanGif(signed)).loops).toBe(0);
  });
});

describe("comprimir y redimensionar un GIF", () => {
  const source = gifOf(Array.from({ length: 6 }, (_, i) => ({ index: square(i * 6, 2), delay: 80, dispose: 2 })));

  it("sigue animado, también si se llama .jpg", async () => {
    for (const name of ["baile.gif", "baile.jpg"]) {
      const res = await runClientTool("comprimir-imagen", [{ name, bytes: source }], COMPRESS, { codec });
      expect(res.outputs[0]).toMatchObject({ name: "baile-comprimida.gif", mime: "image/gif" });
      expect(readGif(res.outputs[0].bytes).blocks).toHaveLength(6);
    }
    const half = await runClientTool("redimensionar-imagen", [{ name: "baile.gif", bytes: source }], RESIZE, { codec });
    expect(half.outputs[0].name).toBe("baile-32x24.gif");
    const gif = readGif(half.outputs[0].bytes);
    expect([gif.width, gif.height, gif.blocks.length, gif.loops]).toEqual([32, 24, 6, 0]);
    expect(film(half.outputs[0].bytes)[1].pixels[10 * 32 + 5]).toBe(film(source)[1].pixels[20 * WIDTH + 10]);
  });

  it("si ya no puede bajar, devuelve el suyo; a otro formato, avisa de que sale un fotograma", async () => {
    const light = await rewriteGif(source, { quality: 100 });
    const res = await runClientTool("comprimir-imagen", [{ name: "a.gif", bytes: light }], COMPRESS, { codec });
    expect(res.outputs[0].note).toBe("NOT_SMALLER");
    expect(res.outputs[0].bytes).toEqual(light);
    // Con un ancho máximo que no lo reduce tampoco sale uno mayor.
    const wide = { ...COMPRESS, ancho_maximo: 1000 };
    const same = await runClientTool("comprimir-imagen", [{ name: "a.gif", bytes: light }], wide, { codec });
    expect(same.outputs[0].bytes).toEqual(light);
    const still = await runClientTool(
      "comprimir-imagen",
      [{ name: "a.gif", bytes: source }],
      { ...COMPRESS, formato: "jpg" },
      { codec },
    );
    expect(still.outputs[0].name).toBe("a-comprimida.jpg");
    expect(still.notes).toEqual(["a.gif: era una animación; el resultado es solo el primer fotograma."]);
  });

  it("una foto del móvil que ya estaba optimizada no sale tumbada ni con sus datos", async () => {
    const turned = b64(JPEG_40x20_ROT6);
    expect(exifOrientation(extractExif(turned))).toBe(6);
    const heavy: ImageCodec = {
      ...codec,
      rgba: undefined,
      encode: async () => new Uint8Array(turned.length + 1).fill(255),
    };
    const photo = await runClientTool("comprimir-imagen", [{ name: "a.jpg", bytes: turned }], COMPRESS, {
      codec: heavy,
    });
    expect(photo.outputs[0].note).toBe("NOT_SMALLER");
    expect(exifOrientation(extractExif(photo.outputs[0].bytes))).toBe(6);
    const webp = await runClientTool("comprimir-imagen", [{ name: "b.webp", bytes: b64(WEBP_EXIF) }], COMPRESS, {
      codec: { ...heavy, encode: async () => new Uint8Array(9000) },
    });
    expect(webp.outputs[0].note).toBe("NOT_SMALLER");
    expect(Buffer.from(webp.outputs[0].bytes).includes("Camara de prueba")).toBe(false);
  });
});
