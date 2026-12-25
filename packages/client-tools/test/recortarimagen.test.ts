// recortar-imagen (D-447): el trozo exacto, sin tocar sus píxeles, y siempre dentro de la imagen.
import { describe, expect, it } from "vitest";

import { cropArea } from "../src/cropgeometry";
import { runClientTool } from "../src/index";
import { rgba, type Rgba } from "../src/rasters";
import { nodeCodec, readImage } from "./image-node";

const OPTIONS = { proporcion: "libre", izquierda: 0, superior: 0, ancho: 0, alto: 0, formato: "mismo", calidad: 92 };
const image = { width: 1200, height: 800 };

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
const run = (files: { name: string; bytes: Uint8Array }[], options: object) =>
  runClientTool("recortar-imagen", files, { ...OPTIONS, ...options }, { codec: nodeCodec() });

describe("el trozo", () => {
  it.each([
    ["libre, lo que se pide", { izquierda: 100, superior: 50, ancho: 300, alto: 200 }, [100, 50, 300, 200]],
    ["libre, sin medidas: hasta el borde", { izquierda: 100, superior: 50 }, [100, 50, 1100, 750]],
    [
      "libre, si se sale se queda en el borde",
      { izquierda: 1100, superior: 790, ancho: 500, alto: 500 },
      [1100, 790, 100, 10],
    ],
    ["fuera de la imagen", { izquierda: 5000, superior: 5000, ancho: 5, alto: 5 }, [1199, 799, 1, 1]],
    ["cuadrada sin dibujar: la mayor, centrada", { proporcion: "1:1" }, [200, 0, 800, 800]],
    ["carné sin dibujar", { proporcion: "26:32" }, [275, 0, 650, 800]],
    ["panorámica", { proporcion: "16:9" }, [0, 62, 1200, 675]],
    [
      "con proporción, el alto sale del ancho",
      { proporcion: "4:3", izquierda: 10, superior: 20, ancho: 400, alto: 7 },
      [10, 20, 400, 300],
    ],
    [
      "con proporción, no se sale",
      { proporcion: "1:1", izquierda: 900, superior: 700, ancho: 400 },
      [900, 700, 100, 100],
    ],
    ["la de la foto", { proporcion: "original", izquierda: 1, superior: 1, ancho: 600 }, [1, 1, 600, 400]],
  ])("%s", (_name, o, [x, y, width, height]) =>
    expect(cropArea(image, { ...OPTIONS, ...o })).toEqual({ x, y, width, height }),
  );
  it("en una foto de otro tamaño, la misma parte", () =>
    expect(
      cropArea({ width: 600, height: 400 }, { ...OPTIONS, izquierda: 100, superior: 50, ancho: 300, alto: 200 }, image),
    ).toEqual({ x: 50, y: 25, width: 150, height: 100 }));
});

describe("la imagen", () => {
  it("PNG: salen esos píxeles, sin cambiar ninguno", async () => {
    const res = await run([await png(60, 40)], { izquierda: 11, superior: 7, ancho: 20, alto: 15 });
    expect(res.outputs.map((o) => o.name)).toEqual(["foto-recortada.png"]);
    const out = await readImage(res.outputs[0].bytes);
    expect([out.width, out.height]).toEqual([20, 15]);
    expect([...out.data.slice(0, 4)]).toEqual([11, 7, 200, 255]);
    expect([...out.data.slice(-4)]).toEqual([30, 21, 200, 255]);
  });
  it("sin elegir nada lo dice en vez de devolver la misma foto", async () => {
    await expect(run([await png(60, 40)], {})).rejects.toMatchObject({
      code: "INVALID_OPTIONS",
      message: "crop_whole",
    });
  });
  it("varias: la misma parte de cada una, y avisa de la que mide distinto y de la que ya tenía esa forma", async () => {
    const files = [await png(60, 40, "a.png"), await png(30, 30, "b.png"), await png(60, 40, "c.png")];
    const res = await run(files, { proporcion: "1:1" });
    const sizes = await Promise.all(
      res.outputs.filter((o) => o.name.endsWith(".png")).map(async (o) => (await readImage(o.bytes)).width),
    );
    expect(sizes).toEqual([40, 30, 40]);
    expect(res.outputs.some((o) => o.name === "imagenes-recortadas.zip")).toBe(true);
    expect(res.notes).toEqual(["b.png: ya tenía esa forma y sale entera."]);
    const scaled = await run([files[0], files[1]], { izquierda: 6, superior: 4, ancho: 30, alto: 20 });
    expect(scaled.notes).toEqual([expect.stringContaining("b.png: no mide lo mismo que la primera")]);
  });
});
