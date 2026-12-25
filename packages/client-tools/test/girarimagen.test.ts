// girar-imagen (D-453): cada píxel en su sitio, y girar lo que se ve hace lo que dice el botón.
import { GIFEncoder } from "gifenc";
import { describe, expect, it } from "vitest";

import { insertExif } from "../src/exif";
import { frames, readGif } from "../src/gif";
import { runClientTool } from "../src/index";
import { rgba, type Rgba } from "../src/rasters";
import { flipped, isStill, rotated, turnMatrix, turnPixels, turnedSize, type Turn } from "../src/turn";
import { nodeCodec, readImage } from "./image-node";

const OPTIONS = { giro: "0", voltear: "no", formato: "mismo", calidad: 92 };
const run = (files: { name: string; bytes: Uint8Array }[], options: object) =>
  runClientTool("girar-imagen", files, { ...OPTIONS, ...options }, { codec: nodeCodec() });

// 3 × 2:  1 2 3
//         4 5 6
const small = Uint32Array.from([1, 2, 3, 4, 5, 6]);
const image = { width: 3, height: 2 };
const ALL: Turn[] = ([0, 90, 180, 270] as const).flatMap((giro) =>
  (["no", "horizontal", "vertical"] as const).map((voltear) => ({ giro, voltear })),
);
const show = (t: Turn) => [...turnPixels(small, image, t)];

/** Cada píxel dice dónde está. */
function map(width: number, height: number): Rgba {
  const px = rgba(width, height);
  for (let i = 0; i < width * height; i += 1) px.data.set([i % width, Math.floor(i / width), 200, 255], i * 4);
  return px;
}
async function file(px: Rgba, format: "png" | "jpg" = "png", name = `foto.${format}`) {
  const codec = nodeCodec();
  const img = await codec.fromRgba!(px);
  return { name, bytes: await codec.encode(img, { width: px.width, height: px.height, format, quality: 1 }) };
}
const at = (px: Rgba, x: number, y: number) => [...px.data.slice((y * px.width + x) * 4, (y * px.width + x) * 4 + 2)];

describe("las cuentas", () => {
  it.each([
    [{ giro: 0, voltear: "no" }, [1, 2, 3, 4, 5, 6]],
    [{ giro: 90, voltear: "no" }, [4, 1, 5, 2, 6, 3]],
    [{ giro: 180, voltear: "no" }, [6, 5, 4, 3, 2, 1]],
    [{ giro: 270, voltear: "no" }, [3, 6, 2, 5, 1, 4]],
    [{ giro: 0, voltear: "horizontal" }, [3, 2, 1, 6, 5, 4]],
    [{ giro: 0, voltear: "vertical" }, [4, 5, 6, 1, 2, 3]],
    [{ giro: 90, voltear: "horizontal" }, [1, 4, 2, 5, 3, 6]],
    [{ giro: 90, voltear: "vertical" }, [6, 3, 5, 2, 4, 1]],
  ] as [Turn, number[]][])("%j", (t, want) => expect(show(t)).toEqual(want));

  it("la matriz lleva las esquinas de la foto a las del resultado", () => {
    for (const t of ALL) {
      const [a, b, c, d, e, f] = turnMatrix(image, t);
      const size = turnedSize(image, t);
      const corners = [
        [0, 0],
        [3, 0],
        [0, 2],
        [3, 2],
      ].map(([x, y]) => `${a * x + c * y + e},${b * x + d * y + f}`);
      expect(corners.sort()).toEqual(
        ["0,0", `0,${size.height}`, `${size.width},0`, `${size.width},${size.height}`].sort(),
      );
    }
  });

  it("cada botón gira o voltea lo que se está viendo, esté como esté", () => {
    for (const t of ALL) {
      const seen = turnPixels(small, image, t);
      const size = turnedSize(image, t);
      const then = (next: Turn) => [...turnPixels(seen, size, next)];
      expect(show(rotated(t, 90)), JSON.stringify(t)).toEqual(then({ giro: 90, voltear: "no" }));
      expect(show(rotated(t, -90)), JSON.stringify(t)).toEqual(then({ giro: 270, voltear: "no" }));
      expect(show(flipped(t, "horizontal")), JSON.stringify(t)).toEqual(then({ giro: 0, voltear: "horizontal" }));
      expect(show(flipped(t, "vertical")), JSON.stringify(t)).toEqual(then({ giro: 0, voltear: "vertical" }));
    }
    expect(isStill(flipped(flipped({ giro: 0, voltear: "no" }, "vertical"), "vertical"))).toBe(true);
  });
});

describe("los archivos", () => {
  it("una foto girada conserva todos sus píxeles; varias salen en un ZIP", async () => {
    const res = await run([await file(map(60, 40)), await file(map(20, 30), "png", "otra.png")], { giro: "90" });
    expect(res.outputs.map((o) => o.name)).toEqual(["foto-girada.png", "otra-girada.png", "imagenes-giradas.zip"]);
    const px = await readImage(res.outputs[0].bytes);
    expect([px.width, px.height]).toEqual([40, 60]);
    for (let y = 0; y < 60; y += 1) for (let x = 0; x < 40; x += 1) expect(at(px, x, y)).toEqual([y, 39 - x]);
  });
  it("sin girar nada lo dice, salvo si la foto lleva la nota de la cámara: entonces sale con los píxeles colocados", async () => {
    const plain = await file(map(60, 40), "jpg");
    await expect(run([plain], {})).rejects.toMatchObject({ code: "INVALID_OPTIONS", message: "turn_none" });
    // Orientación 6: hay que girarla un cuarto a la derecha para verla bien.
    const tiff = Uint8Array.from([
      0x49, 0x49, 42, 0, 8, 0, 0, 0, 1, 0, 0x12, 1, 3, 0, 1, 0, 0, 0, 6, 0, 0, 0, 0, 0, 0, 0,
    ]);
    const phone = { name: "movil.jpg", bytes: insertExif(plain.bytes, tiff) };
    const res = await run([phone, plain], {});
    expect(res.outputs.map((o) => o.name)).toEqual(["movil-girada.jpg", "foto.jpg", "imagenes-giradas.zip"]);
    const px = await readImage(res.outputs[0].bytes);
    expect([px.width, px.height]).toEqual([40, 60]);
    expect(res.outputs[1].bytes).toEqual(plain.bytes);
  });
  it("un GIF animado gira entero, con sus colores y sus tiempos", async () => {
    const gif = GIFEncoder();
    const palette = [
      [255, 255, 255],
      [90, 140, 60],
      [30, 60, 200],
    ];
    for (let f = 0; f < 3; f += 1)
      gif.writeFrame(
        Uint8Array.from({ length: 24 * 16 }, (_, i) => (i % 24 < 4 + f * 5 ? 2 : i % 2)),
        24,
        16,
        {
          palette,
          delay: 100 + f * 20,
          repeat: 0,
        },
      );
    gif.finish();
    const res = await run([{ name: "baile.gif", bytes: gif.bytes() }], { giro: "270", voltear: "horizontal" });
    const film = (bytes: Uint8Array) =>
      Array.from(frames(bytes, readGif(bytes)), (f) => ({ pixels: f.pixels.slice(), delay: f.delay }));
    const [before, after] = [film(gif.bytes()), film(res.outputs[0].bytes)];
    expect(res.outputs[0].name).toBe("baile-girada.gif");
    expect(readGif(res.outputs[0].bytes)).toMatchObject({ width: 16, height: 24 });
    expect(after.map((f) => f.delay)).toEqual(before.map((f) => f.delay));
    const turn: Turn = { giro: 270, voltear: "horizontal" };
    for (const [i, f] of after.entries())
      expect(f.pixels).toEqual(turnPixels(before[i].pixels, { width: 24, height: 16 }, turn));
  });
});
