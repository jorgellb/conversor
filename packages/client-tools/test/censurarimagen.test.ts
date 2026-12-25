// censurar-imagen (D-449): lo tapado no queda en el archivo, y lo demás no cambia.
import { GIFEncoder } from "gifenc";
import { describe, expect, it } from "vitest";

import { insertExif } from "../src/exif";
import { frames, readGif } from "../src/gif";
import { formatZones, hidePixels, parseZones, zoneInside } from "../src/hidezones";
import { runClientTool } from "../src/index";
import { rgba, type Rgba } from "../src/rasters";
import { ToolError } from "../src/tool-error";
import { nodeCodec, readImage } from "./image-node";

const OPTIONS = { zonas: "", estilo: "tapar", color: "#000000", formato: "mismo", calidad: 92 };

/** Ruido: cada píxel, distinto de sus vecinos. */
function noise(width: number, height: number): Rgba {
  const px = rgba(width, height);
  let n = 7;
  for (let i = 0; i < px.data.length; i += 4) {
    n = (n * 1103515245 + 12345) % 2147483648;
    px.data.set([n & 255, (n >> 8) & 255, (n >> 16) & 255, 255], i);
  }
  return px;
}
/** Cada píxel dice dónde está, así que dos cuadros nunca tienen el mismo color medio. */
function map(width: number, height: number): Rgba {
  const px = rgba(width, height);
  for (let i = 0; i < width * height; i += 1)
    px.data.set([(i % width) >> 1, Math.floor(i / width) >> 1, 200, 255], i * 4);
  return px;
}
async function file(px: Rgba, format: "png" | "jpg" = "png") {
  const codec = nodeCodec();
  const img = await codec.fromRgba!(px);
  const bytes = await codec.encode(img, { width: px.width, height: px.height, format, quality: 1 });
  return { name: `foto.${format}`, bytes };
}
const run = (f: { name: string; bytes: Uint8Array }, options: object, locale: "es" | "en" = "es") =>
  runClientTool("censurar-imagen", [f], { ...OPTIONS, ...options }, { codec: nodeCodec(), locale });
const at = (px: Rgba, x: number, y: number) => [...px.data.slice((y * px.width + x) * 4, (y * px.width + x) * 4 + 4)];
/** Un cuadrado azul que cruza por encima de un fondo de rayas. */
function animated(width: number, height: number, count: number): Uint8Array {
  const gif = GIFEncoder();
  const palette = [
    [255, 255, 255],
    [90, 140, 60],
    [30, 60, 200],
  ];
  for (let f = 0; f < count; f += 1) {
    const index = Uint8Array.from({ length: width * height }, (_, i) => {
      const [x, y] = [i % width, Math.floor(i / width)];
      return x >= f * 6 && x < f * 6 + 12 && y >= 4 && y < 20 ? 2 : x % 2;
    });
    gif.writeFrame(index, width, height, { palette, delay: 100 + f * 10, repeat: 0 });
  }
  gif.finish();
  return gif.bytes();
}
/** Colores distintos dentro de un recuadro. */
function colors(px: Rgba, x: number, y: number, width: number, height: number): number {
  const seen = new Set<string>();
  for (let j = y; j < y + height; j += 1) for (let i = x; i < x + width; i += 1) seen.add(at(px, i, j).join());
  return seen.size;
}

describe("las zonas escritas", () => {
  it("se leen con comas, espacios, líneas o punto y coma, y vuelven igual", () => {
    const zones = [
      { x: 1, y: 2, width: 30, height: 40 },
      { x: 5, y: 6, width: 7, height: 8 },
    ];
    expect(parseZones("1, 2, 30, 40\n5 6 7 8\n")).toEqual(zones);
    expect(parseZones(" 1,2,30,40 ; 5,6,7,8 ")).toEqual(zones);
    expect(parseZones(formatZones(zones))).toEqual(zones);
    expect(parseZones("")).toEqual([]);
    for (const bad of ["1, 2, 3", "1, 2, 3, 4, 5", "a, b, c, d", "-1, 2, 3, 4"]) expect(parseZones(bad)).toBeNull();
  });
  it("se quedan dentro de la imagen y cubren los píxeles a medias", () => {
    const image = { width: 100, height: 50 };
    expect(zoneInside({ x: 90, y: 40, width: 50, height: 50 }, image)).toEqual({ x: 90, y: 40, width: 10, height: 10 });
    expect(zoneInside({ x: 10.6, y: 5.2, width: 3.1, height: 2 }, image)).toEqual({ x: 10, y: 5, width: 4, height: 3 });
    expect(zoneInside({ x: 100, y: 0, width: 5, height: 5 }, image)).toBeNull();
    expect(zoneInside({ x: 5, y: 5, width: 0, height: 5 }, image)).toBeNull();
  });
});

describe("lo que queda en cada zona", () => {
  it("con un color, nada de lo que había", async () => {
    const before = noise(120, 80);
    const res = await run(await file(before), { zonas: "10, 20, 60, 30\n100, 70, 500, 500", color: "#1a2B3c" });
    const after = await readImage(res.outputs[0].bytes);
    expect([res.outputs[0].name, res.outputs[0].mime]).toEqual(["foto-censurada.png", "image/png"]);
    expect(res.notes).toEqual(["Se han tapado 2 zonas."]);
    for (let y = 0; y < 80; y += 1)
      for (let x = 0; x < 120; x += 1) {
        const hidden = (x >= 10 && x < 70 && y >= 20 && y < 50) || (x >= 100 && y >= 70);
        expect(at(after, x, y)).toEqual(hidden ? [0x1a, 0x2b, 0x3c, 255] : at(before, x, y));
      }
  });
  it("pixelado, ocho cuadros en el lado largo, y los que tocan en el corto", async () => {
    const res = await run(await file(map(400, 300)), { zonas: "8, 8, 320, 320", estilo: "pixelar" }, "en");
    const after = await readImage(res.outputs[0].bytes);
    expect(colors(after, 8, 8, 320, 292)).toBe(8 * 7);
    expect(at(after, 8, 8)).toEqual(at(after, 47, 48));
    expect(res.notes).toEqual([
      "1 area has been covered.",
      "For an identity document, a card or other written data, covering it with a colour is the safest option.",
    ]);
    // Un renglón de texto: una sola fila de cuadros.
    const line = await readImage(
      (await run(await file(map(400, 300)), { zonas: "0, 0, 400, 20", estilo: "pixelar" })).outputs[0].bytes,
    );
    expect(colors(line, 0, 0, 400, 20)).toBe(8);
  });
  it("difuminado sale solo de los cuadros: dos fotos con los mismos colores medios dan lo mismo", () => {
    const one = noise(160, 160);
    const other = rgba(160, 160);
    // La misma, con cada cuadro de 20 × 20 dado la vuelta: cambia todo menos los colores medios.
    for (let y = 0; y < 160; y += 1)
      for (let x = 0; x < 160; x += 1) {
        const [u, v] = [x - (x % 20) + 19 - (x % 20), y - (y % 20) + 19 - (y % 20)];
        other.data.set(at(one, u, v), (y * 160 + x) * 4);
      }
    expect(one.data).not.toEqual(other.data);
    for (const px of [one, other]) hidePixels(px, "difuminar", [0, 0, 0]);
    expect(one.data).toEqual(other.data);
    // Y sin escalones: de un píxel al siguiente apenas cambia.
    let jump = 0;
    for (let i = 4; i < 160 * 4; i += 1) jump = Math.max(jump, Math.abs(one.data[i] - one.data[i - 4]));
    expect(jump).toBeLessThan(6);
  });
  it("lo transparente no oscurece el pixelado", () => {
    const px = rgba(16, 16);
    for (let i = 0; i < 16 * 16; i += 2) px.data.set([200, 100, 50, 255], i * 4);
    hidePixels(px, "pixelar", [0, 0, 0]);
    expect(at(px, 3, 3)).toEqual([200, 100, 50, 128]);
  });
});

describe("el archivo", () => {
  it("un JPG sale sin metadatos ni la miniatura de la cámara", async () => {
    const jpg = await file(noise(64, 64), "jpg");
    const secret = new TextEncoder().encode("II*\0\x08\0\0\0\0\0\0\0\0\0MINIATURA-SIN-TAPAR");
    const res = await run({ name: "foto.jpg", bytes: insertExif(jpg.bytes, secret) }, { zonas: "0, 0, 64, 64" });
    expect(res.outputs[0].name).toBe("foto-censurada.jpg");
    expect(Buffer.from(res.outputs[0].bytes).includes("MINIATURA")).toBe(false);
    expect(at(await readImage(res.outputs[0].bytes), 30, 30)).toEqual([0, 0, 0, 255]);
  });
  it("un GIF animado queda tapado en todos sus fotogramas y conserva sus tiempos", async () => {
    const gif = animated(40, 30, 4);
    const res = await run({ name: "baile.gif", bytes: gif }, { zonas: "5, 5, 20, 10", color: "#ff0000" });
    const [out] = res.outputs;
    expect([out.name, out.mime]).toEqual(["baile-censurada.gif", "image/gif"]);
    const film = (bytes: Uint8Array) =>
      Array.from(frames(bytes, readGif(bytes)), (f) => ({
        delay: f.delay,
        px: { width: 40, height: 30, data: new Uint8ClampedArray(f.pixels.slice().buffer) },
      }));
    const [before, after] = [film(gif), film(out.bytes)];
    expect(after.map((f) => f.delay)).toEqual(before.map((f) => f.delay));
    for (const [i, { px }] of after.entries())
      for (let y = 0; y < 30; y += 1)
        for (let x = 0; x < 40; x += 1) {
          const hidden = x >= 5 && x < 25 && y >= 5 && y < 15;
          expect(at(px, x, y)).toEqual(hidden ? [255, 0, 0, 255] : at(before[i].px, x, y));
        }
    const soft = await run({ name: "baile.gif", bytes: gif }, { zonas: "0, 0, 40, 30", estilo: "pixelar" });
    for (const { px } of film(soft.outputs[0].bytes)) expect(colors(px, 0, 0, 40, 30)).toBeLessThanOrEqual(8 * 6);
  });
  it("sin zonas, con todas fuera o mal escritas, dice qué hacer", async () => {
    const f = await file(noise(20, 20));
    for (const [zonas, detail] of [
      ["", "zones_none"],
      ["50, 50, 5, 5", "zones_none"],
      ["hola", "zones_format"],
    ]) {
      const err = await run(f, { zonas }).catch((e: unknown) => e);
      expect(err).toBeInstanceOf(ToolError);
      expect(err).toMatchObject({ code: "INVALID_OPTIONS", message: detail });
    }
  });
});
