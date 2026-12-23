import { unzipSync } from "fflate";
import { describe, expect, it } from "vitest";

import { runClientTool, renderScale, stack, toGray, type PdfRenderer, type Raster } from "../src/index";

/** Renderizador falso: cada página es un rectángulo de color de (100 + i) × 50 puntos. */
function fakeRenderer(pages = 3): PdfRenderer {
  return {
    async open() {
      return {
        pageCount: pages,
        pageSize: (i) => ({ width: 100 + i, height: 50 }),
        async render(i, scale): Promise<Raster> {
          const width = Math.round((100 + i) * scale);
          const height = Math.round(50 * scale);
          const data = new Uint8ClampedArray(width * height * 4);
          for (let p = 0; p < data.length; p += 4) data.set([200, 100, 50, 255], p);
          return { width, height, data };
        },
        close() {},
      };
    },
  };
}

// Solo la cabecera: el renderizador es falso, pero un archivo vacío se rechaza antes de abrirlo.
const PDF = new TextEncoder().encode("%PDF-1.7\n");
const encoder = async (img: Raster, format: string) =>
  new TextEncoder().encode(`${format}:${img.width}x${img.height}:${img.data[0]}`);
const OPTS = {
  formato: "jpg",
  color: "color",
  dpi: 144,
  calidad: 85,
  paginas: "todas",
  salida: "una_por_pagina",
  organizacion: "carpeta_por_archivo",
};

describe("pdf-a-jpg / pdf-a-png", () => {
  it("una imagen por página, con rango y nombres como el servidor", async () => {
    const res = await runClientTool(
      "pdf-a-jpg",
      [{ name: "texto.pdf", bytes: PDF }],
      { ...OPTS, paginas: "1, 3" },
      { renderer: fakeRenderer(), encoder },
    );
    const zip = unzipSync(res.outputs[0].bytes);
    expect(Object.keys(zip).sort()).toEqual(["texto-1.jpg", "texto-3.jpg"]);
    expect(new TextDecoder().decode(zip["texto-3.jpg"])).toBe("jpg:204x100:200");
  });

  it("una sola página da una imagen suelta, en gris", async () => {
    const res = await runClientTool(
      "pdf-a-png",
      [{ name: "a.pdf", bytes: PDF }],
      { ...OPTS, paginas: "2", color: "gris" },
      { renderer: fakeRenderer(), encoder },
    );
    expect(res.outputs[0].name).toBe("a-2.png");
    const gray = Math.round(0.299 * 200 + 0.587 * 100 + 0.114 * 50);
    expect(new TextDecoder().decode(res.outputs[0].bytes)).toBe(`png:202x100:${gray}`);
  });

  it("varios PDF en carpetas, y una sola imagen apilada", async () => {
    const files = [
      { name: "a.pdf", bytes: PDF },
      { name: "b.pdf", bytes: PDF },
    ];
    const res = await runClientTool(
      "pdf-a-imagenes",
      files,
      { ...OPTS, formato: "webp", paginas: "1" },
      { renderer: fakeRenderer(), encoder },
    );
    expect(Object.keys(unzipSync(res.outputs[0].bytes)).sort()).toEqual(["a/a-1.webp", "b/b-1.webp"]);
    const one = await runClientTool(
      "pdf-a-png",
      [files[0]],
      { ...OPTS, salida: "una_sola", dpi: 72 },
      { renderer: fakeRenderer(), encoder },
    );
    // La primera página (100 px) queda centrada en 102 px: el píxel (0, 0) es el fondo blanco.
    expect(new TextDecoder().decode(one.outputs[0].bytes)).toBe("png:102x150:255");
  });

  it("pdf-a-webp fuerza WEBP y CMYK no se hace en el navegador", async () => {
    const res = await runClientTool(
      "pdf-a-webp",
      [{ name: "a.pdf", bytes: PDF }],
      { ...OPTS, formato: "jpg", paginas: "1" },
      { renderer: fakeRenderer(), encoder },
    );
    expect(res.outputs[0].name).toBe("a-1.webp");
    await expect(
      runClientTool(
        "pdf-a-jpg",
        [{ name: "a.pdf", bytes: PDF }],
        { ...OPTS, color: "cmyk" },
        { renderer: fakeRenderer(), encoder },
      ),
    ).rejects.toMatchObject({ code: "UNSUPPORTED_FORMAT" });
  });

  it("limita los píxeles por página y por imagen apilada", () => {
    const s = renderScale({ width: 595, height: 842 }, 600, 1_000_000);
    expect(595 * s * 842 * s).toBeLessThanOrEqual(1_000_001);
    const tile = { width: 10, height: 10, data: new Uint8ClampedArray(400).map((_, i) => (i % 4 === 3 ? 255 : 0)) };
    expect(() => stack([tile, tile], 150)).toThrow();
    expect(toGray(tile, 128).data[0]).toBe(0);
  });

  it("una página muy alargada cabe en el lado que admite WebP", () => {
    const s = renderScale({ width: 20, height: 14_400 }, 600, 100_000_000);
    expect(Math.round(14_400 * s)).toBeLessThanOrEqual(16_383);
    expect(Math.round(14_400 * s)).toBeGreaterThan(16_300);
  });

  it("la imagen lleva los ppp con los que se hizo, también si se ha tenido que reducir", async () => {
    // Cabeceras de verdad: JFIF con densidad sin unidades y PNG sin pHYs, como las que escribe el navegador.
    const jpeg = [0xff, 0xd8, 0xff, 0xe0, 0, 16, 0x4a, 0x46, 0x49, 0x46, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 0xff, 0xd9];
    const png = [0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52, ...new Array(17).fill(0)];
    const real = async (_: Raster, format: string) => new Uint8Array(format === "jpg" ? jpeg : png);
    const export1 = async (slug: string, salida: string, renderMaxPixels?: number) => {
      const res = await runClientTool(
        slug,
        [{ name: "a.pdf", bytes: PDF }],
        { ...OPTS, dpi: 300, paginas: "1", salida },
        { renderer: fakeRenderer(), encoder: real, renderMaxPixels },
      );
      return new DataView(res.outputs[0].bytes.buffer, res.outputs[0].bytes.byteOffset);
    };
    for (const salida of ["una_por_pagina", "una_sola"]) {
      const jpg = await export1("pdf-a-jpg", salida);
      expect([jpg.getUint8(13), jpg.getUint16(14), jpg.getUint16(16)]).toEqual([1, 300, 300]);
      const out = await export1("pdf-a-png", salida);
      expect(out.getUint32(37)).toBe(0x70485973); // «pHYs», justo tras IHDR
      expect([out.getUint32(41), out.getUint32(45), out.getUint8(49)]).toEqual([11811, 11811, 1]);
    }
    // 100 × 50 puntos a 300 ppp son 86 806 píxeles: con la mitad de sitio, los ppp de verdad son 300 / √2.
    expect((await export1("pdf-a-jpg", "una_por_pagina", 43_403)).getUint16(14)).toBe(212);
  });
});
