// marca-de-agua-imagen (D-456): dónde cae la marca, que no se sale y que lo demás de la foto no cambia.
import { GIFEncoder } from "gifenc";
import { describe, expect, it } from "vitest";

import { frames, readGif } from "../src/gif";
import { runClientTool } from "../src/index";
import { lay } from "../src/marcaimagen";
import { placeMark } from "../src/photomark";
import { rgba, type Rgba } from "../src/rasters";
import { nodeCodec, readImage } from "./image-node";

const OPTIONS = {
  tipo: "texto",
  texto: "MUESTRA",
  logo: "",
  posicion: "abajo-derecha",
  tamano: 40,
  opacidad: 1,
  color: "#FF0000",
  contorno: false,
  fuente: "sans",
  angulo: 0,
  margen: 5,
  formato: "mismo",
  calidad: 92,
};
/** En vez de letras, un rectángulo de su color de 4 × 1 emes: lo que mide el texto lo sabe el navegador. */
const asked: { text: string; px: number; outline?: string }[] = [];
const fonts = Object.assign(async () => new Uint8Array(), {
  painter: {
    load: async () => undefined,
    measure: () => 4,
    paint(text: string, _face: unknown, px: number, color: string, outline?: { color: string }) {
      asked.push({ text, px, outline: outline?.color });
      const n = parseInt(color.slice(1), 16);
      const ink = rgba(Math.round(px * 4), Math.round(px));
      for (let i = 0; i < ink.data.length; i += 4) ink.data.set([n >> 16, (n >> 8) & 255, n & 255, 255], i);
      return { ...ink, left: 0, top: 0 };
    },
  },
});
const run = (files: { name: string; bytes: Uint8Array }[], options: object) =>
  runClientTool("marca-de-agua-imagen", files, { ...OPTIONS, ...options }, { codec: nodeCodec(), fonts });

function plain(width: number, height: number, color: number[]): Rgba {
  const px = rgba(width, height);
  for (let i = 0; i < px.data.length; i += 4) px.data.set(color, i);
  return px;
}
async function png(px: Rgba, name: string) {
  const codec = nodeCodec();
  const img = await codec.fromRgba!(px);
  return { name, bytes: await codec.encode(img, { width: px.width, height: px.height, format: "png", quality: 1 }) };
}
/** Recuadro de lo que no es del color de fondo. */
function changed(px: Rgba, back: number[]) {
  let [left, top, right, bottom] = [px.width, px.height, -1, -1];
  for (let y = 0; y < px.height; y += 1)
    for (let x = 0; x < px.width; x += 1) {
      const i = (y * px.width + x) * 4;
      if (back.every((v, c) => px.data[i + c] === v)) continue;
      left = Math.min(left, x);
      right = Math.max(right, x + 1);
      top = Math.min(top, y);
      bottom = Math.max(bottom, y + 1);
    }
  return [left, top, right, bottom];
}
const GREEN = [20, 120, 60, 255];

describe("dónde va", () => {
  const photo = { width: 600, height: 400 };
  const mark = { width: 400, height: 100 };
  it("en cada sitio de la rejilla, con su margen", () => {
    const at = (posicion: string) => placeMark(photo, mark, { posicion, tamano: 40, angulo: 0, margen: 5 });
    expect(at("abajo-derecha")).toEqual({ width: 240, height: 60, at: [{ x: 460, y: 350 }] });
    expect(at("arriba-izquierda").at).toEqual([{ x: 140, y: 50 }]);
    expect(at("centro").at).toEqual([{ x: 300, y: 200 }]);
    expect(at("medio-derecha").at).toEqual([{ x: 460, y: 200 }]);
    expect(at("arriba-centro").at).toEqual([{ x: 300, y: 50 }]);
  });
  it("girada y al 100 % tampoco se sale, sea la foto apaisada o vertical", () => {
    for (const size of [photo, { width: 300, height: 900 }])
      for (const shape of [mark, { width: 50, height: 200 }])
        for (const angulo of [-180, -90, -45, 0, 30, 90])
          for (const posicion of ["arriba-izquierda", "centro", "abajo-derecha"]) {
            const p = placeMark(size, shape, { posicion, tamano: 100, angulo, margen: 5 });
            const a = (angulo * Math.PI) / 180;
            const w = (p.width * Math.abs(Math.cos(a)) + p.height * Math.abs(Math.sin(a))) / 2;
            const h = (p.width * Math.abs(Math.sin(a)) + p.height * Math.abs(Math.cos(a))) / 2;
            const [{ x, y }] = p.at;
            const gap = Math.min(size.width, size.height) * 0.05 - 0.001;
            expect(Math.min(x - w, y - h, size.width - x - w, size.height - y - h)).toBeGreaterThanOrEqual(gap);
          }
  });
  it("repetida, llena la foto de lado a lado y no se pisa", () => {
    const p = placeMark(photo, mark, { posicion: "mosaico", tamano: 20, angulo: 0, margen: 5 });
    expect(p.at.length).toBeGreaterThan(20);
    for (const [i, a] of p.at.entries())
      for (const b of p.at.slice(i + 1))
        expect(Math.abs(a.x - b.x) >= p.width || Math.abs(a.y - b.y) >= p.height).toBe(true);
    // Ningún trozo de foto del tamaño de dos marcas se queda sin ella.
    for (let x = 0; x < photo.width; x += 10)
      for (let y = 0; y < photo.height; y += 10)
        expect(p.at.some((m) => Math.abs(m.x - x) <= p.width * 1.5 && Math.abs(m.y - y) <= p.height * 2)).toBe(true);
  });
});

describe("las fotos", () => {
  it("el texto cae en su esquina, al tamaño pedido, y lo demás no cambia", async () => {
    const files = [await png(plain(300, 200, GREEN), "a.png"), await png(plain(200, 400, GREEN), "b.png")];
    asked.length = 0;
    const res = await run(files, {});
    expect(res.outputs.map((o) => o.name)).toEqual(["a-marca.png", "b-marca.png", "imagenes-con-marca.zip"]);
    const px = await readImage(res.outputs[0].bytes);
    expect([px.width, px.height]).toEqual([300, 200]);
    expect(changed(px, GREEN)).toEqual([170, 160, 290, 190]);
    // Se escribe a su tamaño en cada foto (120 y 80 píxeles de ancho), no se estira una sola.
    expect(asked.slice(1).map((a) => a.px)).toEqual([30, 20]);
  });
  it("el contorno contrasta con el color, y sin texto lo dice", async () => {
    const file = await png(plain(300, 200, GREEN), "a.png");
    asked.length = 0;
    await run([file], { contorno: true, color: "#FFFFFF" });
    await run([file], { contorno: true, color: "#102040" });
    expect([...new Set(asked.map((a) => a.outline))]).toEqual(["#000000", "#FFFFFF"]);
    await expect(run([file], { texto: "  " })).rejects.toMatchObject({ message: "mark_text" });
  });
  it("el logo es el archivo que se dice, aunque haya una foto con el mismo nombre", async () => {
    const photo = await png(plain(300, 200, GREEN), "logo.png");
    const logo = await png(plain(50, 50, [250, 200, 0, 255]), "logo.png");
    const res = await run([photo, logo], { tipo: "imagen", logo: "logo.png", opacidad: 0.5, posicion: "centro" });
    expect(res.outputs.map((o) => o.name)).toEqual(["logo-marca.png"]);
    const px = await readImage(res.outputs[0].bytes);
    expect(changed(px, GREEN)).toEqual([110, 60, 190, 140]);
    const i = (100 * 300 + 150) * 4;
    expect([...px.data.slice(i, i + 4)].map((v, c) => Math.abs(v - [135, 160, 30, 255][c]) <= 1)).toEqual(
      Array(4).fill(true),
    );
    await expect(run([photo], { tipo: "imagen" })).rejects.toMatchObject({ message: "mark_logo" });
    await expect(run([logo], { tipo: "imagen", logo: "logo.png" })).rejects.toMatchObject({ message: "mark_logo" });
  });
});

describe("los GIF", () => {
  it("la marca sale en todos los fotogramas y el resto conserva colores y tiempos", async () => {
    const gif = GIFEncoder();
    const palette = [
      [255, 255, 255],
      [90, 140, 60],
      [30, 60, 200],
    ];
    for (let f = 0; f < 3; f += 1)
      gif.writeFrame(
        Uint8Array.from({ length: 60 * 40 }, (_, i) => (i % 60 < 4 + f * 9 ? 2 : i % 2)),
        60,
        40,
        {
          palette,
          delay: 100 + f * 20,
          repeat: 0,
        },
      );
    gif.finish();
    const res = await run([{ name: "baile.gif", bytes: gif.bytes() }], { opacidad: 0.5 });
    expect(res.outputs[0].name).toBe("baile-marca.gif");
    const film = (bytes: Uint8Array) =>
      Array.from(frames(bytes, readGif(bytes)), (f) => ({ pixels: f.pixels.slice(), delay: f.delay }));
    const [before, after] = [film(gif.bytes()), film(res.outputs[0].bytes)];
    expect(after.map((f) => f.delay)).toEqual(before.map((f) => f.delay));
    for (const [f, frame] of after.entries()) {
      const at: number[] = [];
      frame.pixels.forEach((v, i) => v !== before[f].pixels[i] && at.push(i));
      expect(at.length, `fotograma ${f}`).toBe(24 * 6);
      expect(Math.min(...at.map((i) => i % 60))).toBe(34);
      expect(Math.min(...at.map((i) => Math.floor(i / 60)))).toBe(32);
    }
  });
  it("sobre lo transparente, la marca va entera donde se ve y no va donde apenas asoma", () => {
    const layer = rgba(3, 1, new Uint8ClampedArray([200, 0, 0, 128, 200, 0, 0, 20, 200, 0, 0, 128]));
    const frame = rgba(3, 1, new Uint8ClampedArray([0, 0, 0, 0, 0, 0, 0, 0, 0, 100, 0, 255]));
    lay(layer, frame, 0.5);
    expect([...frame.data]).toEqual([200, 0, 0, 255, 0, 0, 0, 0, 100, 50, 0, 255]);
  });
});
