// crear-gif (D-472): fotos en un GIF animado. Se comprueba lo que se vería, leyendo el GIF de vuelta fotograma a fotograma.
import { beforeAll, describe, expect, it } from "vitest";

import encodePng from "@jsquash/png/encode.js";

import { gifPlan, gifSize, type CrearGifOptions } from "../src/creargif";
import { frames, readGif } from "../src/gif";
import { runClientTool } from "../src/index";
import { init, nodeCodec } from "./image-node";

const BASE: CrearGifOptions = {
  segundos: 1,
  tamano: "original",
  ajuste: "entera",
  fondo: "color",
  color_fondo: "#FFFFFF",
  transicion: "ninguna",
  ida_vuelta: false,
  repetir: true,
};
type Paint = (x: number, y: number) => [number, number, number, number?];
async function png(name: string, width: number, height: number, paint: Paint) {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let y = 0, i = 0; y < height; y += 1)
    for (let x = 0; x < width; x += 1, i += 4) {
      const [r, g, b, a = 255] = paint(x, y);
      data.set([r, g, b, a], i);
    }
  return { name, bytes: new Uint8Array(await encodePng({ data, width, height, colorSpace: "srgb" } as ImageData)) };
}
const plain = (name: string, color: [number, number, number, number?], width = 40, height = 20) =>
  png(name, width, height, () => color);
const make = (
  files: { name: string; bytes: Uint8Array }[],
  o: Partial<CrearGifOptions> = {},
  locale: "es" | "en" = "es",
) => runClientTool("crear-gif", files, { ...BASE, ...o }, { codec: nodeCodec(), locale });
const watch = (bytes: Uint8Array) => {
  const gif = readGif(bytes);
  // `frames` pinta siempre sobre los mismos píxeles: hay que copiarlos según salen.
  const seen: { pixels: Uint32Array; delay: number }[] = [];
  for (const f of frames(bytes, gif)) seen.push({ pixels: f.pixels.slice(), delay: f.delay });
  return { gif, seen };
};
const rgb = (c: number) => [c & 255, (c >> 8) & 255, (c >> 16) & 255];

beforeAll(init);

describe("crear-gif", () => {
  it("cada imagen en su orden y con su duración, a la medida de la primera, con márgenes o recortada", async () => {
    const red = await plain("a.png", [200, 0, 0]);
    const blue = await plain("b.png", [0, 0, 200], 20, 20);
    const { outputs, notes } = await make([red, blue], { segundos: 0.5, color_fondo: "#00FF00" });
    expect(outputs.map((o) => [o.name, o.mime])).toEqual([["animacion.gif", "image/gif"]]);
    expect(notes).toEqual(["2 imágenes a 40 × 20\u00a0px; cada vuelta dura 1\u00a0s."]);
    const { gif, seen } = watch(outputs[0].bytes);
    expect([gif.width, gif.height, gif.loops, seen.map((f) => f.delay)]).toEqual([40, 20, 0, [50, 50]]);
    expect(rgb(seen[0].pixels[410])).toEqual([200, 0, 0]);
    expect([rgb(seen[1].pixels[400]), rgb(seen[1].pixels[420])]).toEqual([
      [0, 255, 0],
      [0, 0, 200],
    ]);
    const cropped = watch((await make([red, blue], { ajuste: "recortar" })).outputs[0].bytes);
    expect(rgb(cropped.seen[1].pixels[400])).toEqual([0, 0, 200]);
  });

  it("una foto con miles de colores no sale a franjas: el color medio de cada trozo es el suyo", async () => {
    const sky: Paint = (x, y) => [90 + x / 8, 130 + y / 6, 180 + (x + y) / 16];
    const size = [320, 240] as const;
    const { outputs } = await make([await png("cielo.png", ...size, sky), await plain("b.png", [0, 0, 0], ...size)]);
    const { pixels } = watch(outputs[0].bytes).seen[0];
    const errors: number[] = [];
    let flat = 0;
    for (let y = 0; y < 240; y += 16)
      for (let x = 0; x < 320; x += 16) {
        const [got, want] = [
          [0, 0, 0],
          [0, 0, 0],
        ];
        const colors = new Set<number>();
        for (let j = y; j < y + 16; j += 1)
          for (let i = x; i < x + 16; i += 1) {
            colors.add(pixels[j * 320 + i]);
            rgb(pixels[j * 320 + i]).forEach((v, c) => (got[c] += v / 256));
            sky(i, j).forEach((v, c) => (want[c] += Math.round(v!) / 256));
          }
        errors.push(Math.max(...got.map((v, c) => Math.abs(v - want[c]))));
        flat += Number(colors.size === 1);
      }
    // Sin repartir el error, la media es 3,4 y casi la mitad de los trozos sale de un solo color.
    expect(errors.reduce((a, b) => a + b, 0) / errors.length).toBeLessThan(0.5);
    expect(Math.max(...errors)).toBeLessThan(3);
    expect(flat).toBeLessThan(5);
  });

  it("con fondo transparente, lo que no tiene imagen se ve a través, también en el fundido", async () => {
    const left = await png("a.png", 20, 10, (x) => [200, 0, 0, x < 10 ? 255 : 0]);
    const right = await png("b.png", 20, 10, (x) => [0, 0, 200, x < 10 ? 0 : 255]);
    for (const transicion of ["ninguna", "fundido"] as const) {
      const { seen } = watch((await make([left, right], { fondo: "transparente", transicion })).outputs[0].bytes);
      // Los pasos del fundido que se ven igual se juntan: la segunda es la que está puesta al cabo de un segundo.
      let time = 0;
      const second = seen.find((f) => (time += f.delay) > 100)!;
      expect([seen[0].pixels[0] !== 0, seen[0].pixels[15]]).toEqual([true, 0]);
      expect([second.pixels[0], second.pixels[15] !== 0]).toEqual([0, true]);
    }
  });

  it("el fundido pasa poco a poco de una a otra y deja la siguiente limpia", async () => {
    const files = [await plain("a.png", [0, 0, 0]), await plain("b.png", [240, 240, 240])];
    const { seen } = watch((await make(files, { transicion: "fundido" })).outputs[0].bytes);
    const levels = seen.slice(0, 7).map((f) => rgb(f.pixels[0])[0]);
    expect(levels[0]).toBe(0);
    expect(levels.slice(0, 7)).toEqual(levels.slice(0, 7).toSorted((a, b) => a - b));
    expect(levels[6]).toBe(240);
    expect(seen.reduce((n, f) => n + f.delay, 0)).toBe(200);
  });

  it("con una sola imagen, o con una animación: lo dice", async () => {
    const one = await plain("a.png", [1, 2, 3]);
    await expect(make([one])).rejects.toMatchObject({ code: "INVALID_OPTIONS", message: "gif_one" });
    const moving = {
      name: "se mueve.gif",
      bytes: (await make([one, await plain("b.png", [9, 9, 9])])).outputs[0].bytes,
    };
    const codec = nodeCodec();
    const still = await codec.decode(one);
    const { notes, outputs } = await runClientTool("crear-gif", [one, moving], BASE, {
      codec: { ...codec, decode: async (f) => (f.name.endsWith(".gif") ? still : codec.decode(f)) },
      locale: "en",
    });
    expect(outputs[0].name).toBe("animation.gif");
    expect(notes[1]).toBe("se mueve.gif: it was an animation; the result is only the first frame.");
  });

  it("la medida: el lado largo de la primera, sin agrandar", () => {
    expect(gifSize({ width: 4000, height: 3000 }, "640")).toEqual({ width: 640, height: 480 });
    expect(gifSize({ width: 3000, height: 4000 }, "480")).toEqual({ width: 360, height: 480 });
    expect(gifSize({ width: 200, height: 100 }, "1080")).toEqual({ width: 200, height: 100 });
    expect(gifSize({ width: 4000, height: 10 }, "original")).toEqual({ width: 4000, height: 10 });
    expect(gifSize({ width: 4000, height: 1 }, "320")).toEqual({ width: 320, height: 1 });
  });

  it("el orden: de ida y vuelta sin repetir los extremos, y sin bucle la última se queda", () => {
    const shape = (o: Partial<CrearGifOptions>, count = 4) => gifPlan(count, { ...BASE, ...o });
    expect(shape({ ida_vuelta: true }).map((s) => s.from)).toEqual([0, 1, 2, 3, 2, 1]);
    expect(shape({ ida_vuelta: true }, 2).map((s) => s.from)).toEqual([0, 1]);
    const once = shape({ transicion: "fundido", repetir: false }, 2);
    expect(once.at(-1)).toEqual({ from: 1, to: 1, mix: 0, delay: 100 });
    expect(shape({ transicion: "fundido" }, 2).at(-1)).toMatchObject({ from: 1, to: 0 });
    // Con una décima por imagen no cabe el fundido, y la duración pedida se respeta siempre.
    for (const segundos of [0.05, 0.1, 0.2, 0.33, 1, 10])
      for (const transicion of ["ninguna", "fundido"] as const) {
        const plan = shape({ segundos, transicion }, 3);
        expect(plan.reduce((n, s) => n + s.delay, 0)).toBe(Math.round(segundos * 100) * 3);
        expect(Math.min(...plan.map((s) => s.delay))).toBeGreaterThanOrEqual(Math.min(7, Math.round(segundos * 100)));
      }
  });
});
