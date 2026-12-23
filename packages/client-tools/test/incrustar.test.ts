// Imágenes que entran en un PDF (D-373): perfil de color, orientación de las fotos, peso de los PNG y datos de la cámara.
import { readFileSync } from "node:fs";

import { PDFName, PDFRawStream } from "@cantoo/pdf-lib";
import { zlibSync } from "fflate";
import { describe, expect, it } from "vitest";

import { crc32 } from "../src/dpi";
import { applyEdits } from "../src/edit";
import { insertExif } from "../src/exif";
import { runClientTool } from "../src/index";
import { orient, rgba, type Rgba } from "../src/rasters";
import { makePdf, open } from "./helpers";
import { nodeCodec } from "./image-node";
import { nodeRenderer } from "./pdfium-node";

const fixture = (name: string) => new Uint8Array(readFileSync(new URL(`./fixtures/${name}`, import.meta.url)));
/** Un sRGB con el rojo y el verde cambiados: si el perfil se pierde, se ve a la legua. */
const SWAPPED = fixture("rojo-por-verde.icc");
const SRGB = fixture("srgb.icc");

const PAGE = {
  tamano_pagina: "segun_imagen",
  dpi: 72,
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

// ——— Un codificador de PNG con todos los tipos y filtros ———

const chunk = (type: string, data: Uint8Array) => {
  const body = new Uint8Array([...new TextEncoder().encode(type), ...data]);
  const out = new Uint8Array(body.length + 8);
  new DataView(out.buffer).setUint32(0, data.length);
  out.set(body, 4);
  new DataView(out.buffer).setUint32(body.length + 4, crc32(body));
  return out;
};
const join = (parts: Uint8Array[]) => new Uint8Array(Buffer.concat(parts));

/** `samples`: bytes sin filtrar de cada fila. Cada fila usa un filtro distinto, por turno, salvo que se pida uno. */
function png(
  w: number,
  h: number,
  depth: number,
  type: number,
  samples: Uint8Array,
  extra: Uint8Array[] = [],
  only?: number,
): Uint8Array {
  const line = samples.length / h;
  const bpp = Math.max(1, ({ 0: 1, 2: 3, 3: 1, 4: 2, 6: 4 }[type]! * depth) / 8);
  const rows = new Uint8Array(samples.length + h);
  const at = (x: number, y: number) => (x < 0 || y < 0 ? 0 : samples[y * line + x]);
  for (let y = 0; y < h; y += 1) {
    const filter = only ?? y % 5;
    rows[y * (line + 1)] = filter;
    for (let x = 0; x < line; x += 1) {
      const [a, b, c] = [at(x - bpp, y), at(x, y - 1), at(x - bpp, y - 1)];
      const p = a + b - c;
      const nearest = [a, b, c].reduce((best, v) => (Math.abs(p - v) < Math.abs(p - best) ? v : best));
      rows[y * (line + 1) + 1 + x] = at(x, y) - [0, a, b, (a + b) >> 1, nearest][filter];
    }
  }
  const head = new Uint8Array(13);
  const view = new DataView(head.buffer);
  view.setUint32(0, w);
  view.setUint32(4, h);
  head.set([depth, type], 8);
  return join([
    new Uint8Array([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10]),
    chunk("IHDR", head),
    ...extra,
    chunk("IDAT", zlibSync(rows)),
    chunk("IEND", new Uint8Array()),
  ]);
}

const iccp = (icc: Uint8Array) => chunk("iCCP", join([new Uint8Array([0x78, 0, 0]), zlibSync(icc)]));

const W = 24;
const H = 20;
/** Un degradado con cambios en las dos direcciones; el cuarto canal es la transparencia. */
const value = (x: number, y: number, k: number) => [x * 10, y * 12, (x * y) % 256, 255 - x * 9][k] & 255;
const fill = (bytesPerPixel: number, of: (x: number, y: number, k: number) => number) =>
  Uint8Array.from({ length: W * H * bytesPerPixel }, (_, i) => {
    const pixel = Math.floor(i / bytesPerPixel);
    return of(pixel % W, Math.floor(pixel / W), i % bytesPerPixel);
  });
const PALETTE = chunk(
  "PLTE",
  Uint8Array.from({ length: 48 }, (_, i) => (i * 37) % 256),
);
const packed4 = Uint8Array.from({ length: (W / 2) * H }, (_, i) => (i * 7) % 256);
const shade = (y: number, a: number) => Math.round((y * a + 255 * (255 - a)) / 255);

type Colour = (x: number, y: number) => number[];
const paletteAt = (x: number, y: number) => (packed4[y * (W / 2) + (x >> 1)] >> (x % 2 ? 0 : 4)) & 15;
const paletteColour: Colour = (x, y) => [0, 1, 2].map((k) => ((paletteAt(x, y) * 3 + k) * 37) % 256);
const rgb: Colour = (x, y) => [0, 1, 2].map((k) => value(x, y, k));
const gray: Colour = (x, y) => [0, 0, 0].map(() => value(x, y, 0));

const PNGS: Record<string, { bytes: Uint8Array; shown: Colour }> = {
  gris: { bytes: png(W, H, 8, 0, fill(1, value)), shown: gray },
  "gris de 16 bits": {
    bytes: png(
      W,
      H,
      16,
      0,
      fill(2, (x, y, k) => (k ? 77 : value(x, y, 0))),
    ),
    shown: gray,
  },
  RGB: { bytes: png(W, H, 8, 2, fill(3, value)), shown: rgb },
  "RGB de 16 bits": {
    bytes: png(
      W,
      H,
      16,
      2,
      fill(6, (x, y, k) => (k % 2 ? 99 : value(x, y, k / 2))),
    ),
    shown: rgb,
  },
  "paleta de 4 bits": { bytes: png(W, H, 4, 3, packed4, [PALETTE]), shown: paletteColour },
  "paleta con transparencia": {
    bytes: png(W, H, 4, 3, packed4, [PALETTE, chunk("tRNS", new Uint8Array([0, 128]))]),
    shown: (x, y) => paletteColour(x, y).map((v) => shade(v, [0, 128][paletteAt(x, y)] ?? 255)),
  },
  "gris con transparencia": {
    bytes: png(
      W,
      H,
      8,
      4,
      fill(2, (x, y, k) => value(x, y, k * 3)),
    ),
    shown: (x, y) => gray(x, y).map((v) => shade(v, value(x, y, 3))),
  },
  "RGB con transparencia": {
    bytes: png(W, H, 8, 6, fill(4, value)),
    shown: (x, y) => rgb(x, y).map((v) => shade(v, value(x, y, 3))),
  },
  "RGB con transparencia de 16 bits": {
    bytes: png(
      W,
      H,
      16,
      6,
      fill(8, (x, y, k) => (k % 2 ? 12 : value(x, y, k / 2))),
    ),
    shown: (x, y) => rgb(x, y).map((v) => shade(v, value(x, y, 3))),
  },
  "RGB con canal opaco": {
    bytes: png(
      W,
      H,
      8,
      6,
      fill(4, (x, y, k) => (k === 3 ? 255 : value(x, y, k))),
    ),
    shown: rgb,
  },
  "un color transparente": {
    bytes: png(W, H, 8, 2, fill(3, value), [chunk("tRNS", new Uint8Array([0, 0, 0, 0, 0, 0]))]),
    shown: (x, y) => (rgb(x, y).some(Boolean) ? rgb(x, y) : [255, 255, 255]),
  },
};

// ——— Utilidades ———

async function shown(pdf: Uint8Array, scale = 1): Promise<Rgba> {
  const doc = await nodeRenderer.open(pdf);
  try {
    return await doc.render(0, scale);
  } finally {
    doc.close();
  }
}

const at = (img: Rgba, x: number, y: number) =>
  Array.from(img.data.subarray((Math.floor(y) * img.width + Math.floor(x)) * 4).subarray(0, 3));

function worst(img: Rgba, colour: Colour): number {
  let most = 0;
  for (let y = 0; y < H; y += 1)
    for (let x = 0; x < W; x += 1) {
      const real = colour(x, y);
      at(img, x, y).forEach((v, k) => (most = Math.max(most, Math.abs(v - real[k]))));
    }
  return most;
}

async function toPdf(...files: [string, Uint8Array][]): Promise<Uint8Array> {
  const inputs = files.map(([name, bytes]) => ({ name, bytes }));
  return (await runClientTool("imagenes-a-pdf", inputs, PAGE)).outputs[0].bytes;
}

async function streams(pdf: Uint8Array): Promise<PDFRawStream[]> {
  const all = [...(await open(pdf)).context.enumerateIndirectObjects()].map(([, obj]) => obj);
  return all.filter((obj): obj is PDFRawStream => obj instanceof PDFRawStream);
}

const COLOURS = [
  [220, 40, 30],
  [30, 170, 60],
  [30, 60, 220],
  [240, 220, 30],
];
/** Un color por cuadrante: rojo, verde / azul, amarillo (tal como se guarda). */
function quadrants(width: number, height: number): Rgba {
  const img = rgba(width, height);
  for (let i = 0; i < width * height; i += 1) {
    const [x, y] = [i % width, Math.floor(i / width)];
    img.data.set([...COLOURS[(y < height / 2 ? 0 : 2) + (x < width / 2 ? 0 : 1)], 255], i * 4);
  }
  return img;
}

async function jpeg(img: Rgba): Promise<Uint8Array> {
  const codec = nodeCodec();
  return codec.encode(await codec.fromRgba!(img), {
    width: img.width,
    height: img.height,
    format: "jpg",
    quality: 0.95,
  });
}

const app2 = (icc: Uint8Array) => {
  const body = join([new TextEncoder().encode("ICC_PROFILE\0"), new Uint8Array([1, 1]), icc]);
  return join([new Uint8Array([0xff, 0xe2, (body.length + 2) >> 8, (body.length + 2) & 255]), body]);
};
const withProfile = (jpg: Uint8Array, icc: Uint8Array) => join([jpg.subarray(0, 2), app2(icc), jpg.subarray(2)]);

const orientation = (o: number) =>
  new Uint8Array([0x4d, 0x4d, 0, 0x2a, 0, 0, 0, 8, 0, 1, 1, 0x12, 0, 3, 0, 0, 0, 1, 0, o, 0, 0, 0, 0, 0, 0]);

// ——— Pruebas ———

describe("PNG dentro de un PDF", () => {
  it.each(Object.keys(PNGS))("%s: sale igual, punto a punto", async (name) => {
    const { bytes, shown: colour } = PNGS[name];
    expect(worst(await shown(await toPdf(["a.png", bytes])), colour)).toBeLessThanOrEqual(1);
  });

  it("una foto en PNG no engorda, con transparencia o sin ella", async () => {
    let seed = 1;
    const noise = () => (seed = (seed * 48271) % 2147483647) % 7;
    for (const channels of [3, 4]) {
      const size = 300;
      const data = new Uint8Array(size * size * channels);
      for (let i = 0; i < data.length; i += 1) {
        const [p, k] = [Math.floor(i / channels), i % channels];
        data[i] = k === 3 ? 255 - (p % size) / 2 : 40 + ((p % size) + Math.floor(p / size)) / (3 + k) + noise();
      }
      const bytes = png(size, size, 8, channels === 4 ? 6 : 2, data, [], 1);
      expect((await toPdf(["foto.png", bytes])).length).toBeLessThan(bytes.length * 1.1);
    }
  });

  it("uno cortado sigue siendo un archivo dañado", async () => {
    await expect(toPdf(["roto.png", PNGS.RGB.bytes.subarray(0, 80)])).rejects.toMatchObject({
      message: "file_damaged:roto.png",
    });
  });
});

describe("perfil de color", () => {
  it("un JPEG y los PNG se ven con el suyo", async () => {
    const swapped: Colour = (x, y) => [value(x, y, 1), value(x, y, 0), value(x, y, 2)];
    const plain = png(W, H, 8, 2, fill(3, value), [iccp(SWAPPED)]);
    const alpha = png(
      W,
      H,
      8,
      6,
      fill(4, (x, y, k) => (k === 3 ? 255 : value(x, y, k))),
      [iccp(SWAPPED)],
    );
    for (const bytes of [plain, alpha])
      expect(worst(await shown(await toPdf(["a.png", bytes])), swapped)).toBeLessThan(6);
    const palette = png(W, H, 4, 3, packed4, [iccp(SWAPPED), PALETTE]);
    const colour: Colour = (x, y) => [1, 0, 2].map((k) => paletteColour(x, y)[k]);
    expect(worst(await shown(await toPdf(["a.png", palette])), colour)).toBeLessThan(6);
    const photo = await shown(await toPdf(["a.jpg", withProfile(await jpeg(quadrants(40, 20)), SWAPPED)]));
    at(photo, 5, 5).forEach((v, k) => expect(Math.abs(v - [40, 220, 30][k])).toBeLessThan(12));
  });

  it("va una sola vez por documento, y no si es sRGB o no encaja con la imagen", async () => {
    const profileCount = async (...icc: Uint8Array[]) => {
      const photos = await Promise.all(icc.map(async (p) => withProfile(await jpeg(quadrants(40, 20)), p)));
      const pdf = await toPdf(...photos.map((p, i): [string, Uint8Array] => [`${i}.jpg`, p]));
      return (await streams(pdf)).filter((s) => s.dict.has(PDFName.of("Alternate"))).length;
    };
    expect(await profileCount(SWAPPED, SWAPPED, SWAPPED)).toBe(1);
    expect(await profileCount(SRGB)).toBe(0);
    expect(await profileCount(SWAPPED.subarray(0, 200))).toBe(0);
    const cmyk = SWAPPED.slice();
    cmyk.set(new TextEncoder().encode("CMYK"), 16);
    expect(await profileCount(cmyk)).toBe(0);
  });
});

describe("fotos de móvil", () => {
  /** Los cuatro cuadrantes de la zona de la página donde está la foto. */
  const corners = (img: Rgba, x: number, y: number, w: number, h: number) =>
    [0.25, 0.75].flatMap((v) => [0.25, 0.75].map((u) => at(img, x + w * u, y + h * v)));
  const same = (a: number[][], b: number[][]) => a.every((c, i) => c.every((v, k) => Math.abs(v - b[i][k]) < 45));

  it.each([1, 2, 3, 4, 5, 6, 7, 8])(
    "orientación %i: derecha en el editor, en la marca de agua y en Montar PDF",
    async (o) => {
      const stored = quadrants(80, 40);
      const upright = orient(stored, o);
      const data = insertExif(await jpeg(stored), orientation(o));
      const [w, h] = [upright.width, upright.height];
      const wanted = corners(upright, 0, 0, w, h);

      const edited = await applyEdits(await makePdf("a.pdf", 1, { text: false }), {
        pages: [{ source: 0, objects: [{ type: "image", x: 20, y: 30, width: w, height: h, data, format: "jpg" }] }],
      });
      expect(same(corners(await shown(edited.bytes), 20, 30, w, h), wanted)).toBe(true);

      const file = { name: "foto.jpg", bytes: data };
      const board = await runClientTool("montar-pdf", [file], {
        docs: [{ name: "m", pages: [{ file: 0, page: 0, rotate: 0 }] }],
      });
      const page = await shown(board.outputs[0].bytes);
      expect(page.width > page.height).toBe(w > h);
      expect(same(corners(page, 0, 0, page.width, page.height), wanted)).toBe(true);

      const marked = await runClientTool("marca-de-agua-pdf", [await makePdf("a.pdf", 1, { text: false }), file], {
        tipo: "imagen",
        paginas: "",
        escala_imagen: 50,
        opacidad: 1,
        angulo: 0,
        posicion: "centro",
        mosaico: false,
        capa: "encima",
        margen: 10,
      });
      const stamp = await shown(marked.outputs[0].bytes);
      const [mw, mh] = [100, (100 * h) / w];
      expect(same(corners(stamp, (stamp.width - mw) / 2, (stamp.height - mh) / 2, mw, mh), wanted)).toBe(true);
    },
  );

  it("ni la ubicación ni el vídeo de una foto en movimiento pasan al PDF", async () => {
    const secret = new TextEncoder().encode("MM-GPS-SECRETO");
    const video = new TextEncoder().encode("ftypVIDEO-SECRETO".repeat(200));
    const photo = await jpeg(quadrants(40, 20));
    const pdf = await toPdf(["movil.jpg", join([insertExif(photo, secret), video])]);
    expect(Buffer.from(pdf).includes("SECRETO")).toBe(false);
    const [image] = (await streams(pdf)).filter((s) => String(s.dict.get(PDFName.of("Filter"))) === "/DCTDecode");
    expect(image.contents).toEqual(photo); // sin recomprimir: los mismos bytes
  });
});
