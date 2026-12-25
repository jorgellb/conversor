// Cuánto mide la página de cada imagen y en qué formato entra en el PDF (D-434).
import { PDFName, PDFRawStream } from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { crc32, imageDpi, setJpegDpi, setPngDpi } from "../src/dpi";
import { insertExif } from "../src/exif";
import { runClientTool } from "../src/index";
import { makePdf, open } from "./helpers";
import { nodeCodec } from "./image-node";
import { JPEG_40x20, JPEG_40x20_ROT6, PNG_30x30, WEBP_PHOTO, b64 } from "./images.fixture";
import { GIF_ANIM } from "./images-f5.fixture";

const WHOLE = {
  tamano_pagina: "segun_imagen",
  dpi: null,
  ancho: 210,
  alto: 297,
  unidad: "mm",
  orientacion: "auto",
  margen: "0",
  margen_personalizado: 0,
  unir: true,
  marcadores: false,
  ajuste: "encajar",
};

async function pageOf(bytes: Uint8Array, options: object = {}, name = "a.jpg"): Promise<[number, number]> {
  const res = await runClientTool("imagenes-a-pdf", [{ name, bytes }], { ...WHOLE, ...options }, env);
  const { width, height } = (await open(res.outputs[0].bytes)).getPage(0).getSize();
  return [Math.round(width * 10) / 10, Math.round(height * 10) / 10];
}

const codec = nodeCodec();
const toPng = async (file: { name: string; bytes: Uint8Array }) => {
  const img = await codec.decode(file);
  return codec.encode(img, { width: img.width, height: img.height, format: "png", quality: 1 });
};
const env = { codec, toPng };

/** PNG con distinta resolución a lo ancho y a lo alto, como los de un fax. */
function fax(png: Uint8Array, x: number, y: number): Uint8Array {
  const out = setPngDpi(png, x);
  const view = new DataView(out.buffer);
  const at = 33; // detrás de IHDR
  view.setUint32(at + 12, Math.round(y / 0.0254));
  view.setUint32(at + 17, crc32(out.subarray(at + 4, at + 17)));
  return out;
}

/** EXIF con 300 puntos por pulgada (o por centímetro). */
function density(value: number, unit: number): Uint8Array {
  const b = new Uint8Array(66);
  const v = new DataView(b.buffer);
  b.set([0x4d, 0x4d, 0, 42]);
  v.setUint32(4, 8);
  v.setUint16(8, 3);
  [
    [0x011a, 5, 50],
    [0x011b, 5, 50],
  ].forEach(([tag, type, at], i) => {
    v.setUint16(10 + i * 12, tag);
    v.setUint16(12 + i * 12, type);
    v.setUint32(14 + i * 12, 1);
    v.setUint32(18 + i * 12, at);
  });
  v.setUint16(34, 0x0128);
  v.setUint16(36, 3);
  v.setUint32(38, 1);
  v.setUint16(42, unit);
  v.setUint32(50, value);
  v.setUint32(54, 1);
  return b;
}

describe("lo que mide una imagen en el PDF", () => {
  const jpeg = b64(JPEG_40x20);
  const png = b64(PNG_30x30);

  it("lee la resolución que dice la imagen y no se cree la que ponen los programas por defecto", () => {
    expect(imageDpi(setJpegDpi(jpeg, 300))).toEqual([300, 300]);
    expect(imageDpi(setPngDpi(png, 200))!.map(Math.round)).toEqual([200, 200]);
    for (const dpi of [1, 72, 96, 9600]) {
      expect(imageDpi(setJpegDpi(jpeg, dpi))).toBeNull();
      expect(imageDpi(setPngDpi(png, dpi))).toBeNull();
    }
    const bare = new Uint8Array([...jpeg.slice(0, 2), ...jpeg.slice(jpeg[3] === 0xe0 ? 20 : 2)]);
    expect(imageDpi(insertExif(bare, density(300, 2)))).toEqual([300, 300]);
    expect(imageDpi(insertExif(bare, density(100, 3)))).toEqual([254, 254]);
    expect(imageDpi(insertExif(bare, density(72, 2)))).toBeNull();
  });

  it("«Según la imagen» usa la suya, la que se escriba o 150", async () => {
    expect(await pageOf(setJpegDpi(jpeg, 300))).toEqual([9.6, 4.8]);
    expect(await pageOf(setJpegDpi(jpeg, 300), { dpi: 72 })).toEqual([40, 20]);
    expect(await pageOf(setJpegDpi(jpeg, 72))).toEqual([19.2, 9.6]);
    expect(await pageOf(setJpegDpi(jpeg, 300), { margen: "personalizado", margen_personalizado: 25.4 })).toEqual([
      153.6, 148.8,
    ]);
    // Girada por su EXIF, y un fax: el doble de puntos a lo ancho que a lo alto.
    expect(await pageOf(setJpegDpi(b64(JPEG_40x20_ROT6), 300))).toEqual([4.8, 9.6]);
    expect(await pageOf(fax(png, 200, 100), {}, "fax.png")).toEqual([10.8, 21.6]);
  });

  it("en una hoja, el fax no sale aplastado ni apaisado", async () => {
    const res = await runClientTool(
      "imagenes-a-pdf",
      [{ name: "fax.png", bytes: fax(png, 200, 100) }],
      { ...WHOLE, tamano_pagina: "personalizado", ancho: 100, alto: 200 },
      env,
    );
    const page = (await open(res.outputs[0].bytes)).getPage(0);
    expect(page.getHeight()).toBeGreaterThan(page.getWidth());
  });

  it("una foto WEBP entra en JPG; una animación avisa de que sale un fotograma", async () => {
    const files = [
      { name: "foto.webp", bytes: b64(WEBP_PHOTO) },
      { name: "baile.gif", bytes: b64(GIF_ANIM) },
    ];
    const only = await runClientTool("webp-a-pdf", files.slice(0, 1), WHOLE, env);
    const filters = (await open(only.outputs[0].bytes)).context
      .enumerateIndirectObjects()
      .flatMap(([, o]) => (o instanceof PDFRawStream ? [String(o.dict.get(PDFName.of("Filter")))] : []));
    expect(filters).toContain("/DCTDecode");
    expect(only.notes).toHaveLength(1);
    expect(only.notes[0]).toContain("JPG de alta calidad");
    const both = await runClientTool("imagenes-a-pdf", files, WHOLE, { codec, toPng: async () => png });
    expect(both.notes).toHaveLength(3);
    expect(both.notes[2]).toBe("baile.gif: era una animación; en el PDF está solo el primer fotograma.");
  });
});

describe("montar-pdf", () => {
  it("una foto no hace una página más grande que las del documento", async () => {
    const big = await codec.encode(
      { width: 1, height: 1, source: { data: new Uint8ClampedArray([9, 9, 9, 255]), width: 1, height: 1 } },
      { width: 4000, height: 3000, format: "jpg", quality: 0.5 },
    );
    const files = [
      await makePdf("a.pdf", 1),
      { name: "foto.jpg", bytes: big },
      { name: "escaneo.jpg", bytes: setJpegDpi(big, 200) },
    ];
    const page = (file: number) => ({ file, page: 0, rotate: 0 });
    const sizes = async (pages: object[]) => {
      const res = await runClientTool("montar-pdf", files, { docs: [{ name: "x", pages }] }, env);
      return (await open(res.outputs[0].bytes)).getPages().map((p) => [p.getWidth(), p.getHeight()].map(Math.round));
    };
    const [sheet, photo, scan] = await sizes([page(0), page(1), page(2)]);
    expect(Math.max(...photo)).toBeLessThanOrEqual(Math.max(...sheet));
    expect(Math.min(...photo)).toBeLessThanOrEqual(Math.min(...sheet));
    expect(photo[0] / photo[1]).toBeCloseTo(4 / 3, 1);
    expect(scan).toEqual([1440, 1080]);
    expect(await sizes([page(1)])).toEqual([[794, 595]]);
  });
});
