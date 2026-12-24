// Archivos raros en las herramientas del navegador (2026-12-09): vacíos, cortados, con otra extensión, sin páginas,
// imágenes enormes y nombres con caracteres raros. Cada caso tiene que acabar en un error con su código y un detail con
// texto (apps/web/messages, errors.details), nunca en «Algo ha fallado», en un resultado vacío o sin memoria.
import { readFileSync } from "node:fs";
import path from "node:path";

import { PDFDocument, PDFName } from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { checkImagePixels, checkInputs, guardCodec } from "../src/inputs";
import { ToolError, loadPdf, runClientTool, stem, type InFile, type Raster, type RenderDoc } from "../src/index";
import { openPdfFile } from "../src/render";
import { imageSize } from "../src/sniff";
import { makePdf } from "./helpers";
import { JPEG_40x20, PNG_30x30, WEBP_EXIF, b64 } from "./images.fixture";
import { nodeRenderer } from "./pdfium-node";
import type { ImageCodec } from "../src/imagetools";

type Tool = { slug_es: string; options_schema: { properties: Record<string, { default?: unknown }> } };
const REGISTRY: Tool[] = JSON.parse(
  readFileSync(path.join(import.meta.dirname, "..", "..", "registry", "registry.json"), "utf-8"),
).tools;

function defaults(slug: string): Record<string, unknown> {
  const tool = REGISTRY.find((t) => t.slug_es === slug)!;
  return Object.fromEntries(Object.entries(tool.options_schema.properties).map(([k, p]) => [k, p.default ?? null]));
}

/** El error que lanza `run`, para comprobar código y detalle a la vez. */
async function failure(run: () => Promise<unknown>): Promise<{ code: string; detail: string }> {
  try {
    await run();
  } catch (err) {
    expect(err, String(err)).toBeInstanceOf(ToolError);
    return { code: (err as ToolError).code, detail: (err as ToolError).message };
  }
  throw new Error("no ha fallado");
}

/** Los primeros bytes de un PDF válido y luego basura: pdf-lib lo abría sin páginas. */
async function truncated(name: string): Promise<InFile> {
  const ok = await makePdf(name, 3);
  const garbage = Uint8Array.from({ length: 4000 }, (_, i) => (i * 7919) & 255);
  return { name, bytes: new Uint8Array([...ok.bytes.subarray(0, 300), ...garbage]) };
}

async function zeroPages(name: string): Promise<InFile> {
  return { name, bytes: await (await PDFDocument.create()).save({ addDefaultPage: false }) };
}

/** Cabecera de un PNG de `w` × `h` (sin datos de imagen: basta para leer su tamaño). */
function pngHeader(w: number, h: number): Uint8Array {
  const b = new Uint8Array(33);
  b.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52]);
  new DataView(b.buffer).setUint32(16, w);
  new DataView(b.buffer).setUint32(20, h);
  b.set([8, 2, 0, 0, 0], 24);
  return b;
}

// Las herramientas de PDF que no necesitan PDFium, con las opciones del formulario.
const PDF_TOOLS: [string, Record<string, unknown>][] = [
  ["unir-pdf", {}],
  ["dividir-pdf", {}],
  ["girar-pdf", {}],
  ["eliminar-paginas-pdf", { paginas: "1" }],
  ["extraer-paginas-pdf", {}],
  ["organizar-pdf", {}],
  ["numerar-paginas-pdf", {}],
  ["marca-de-agua-pdf", {}],
  ["cambiar-tamano-pagina-pdf", {}],
  ["varias-paginas-por-hoja", {}],
  ["folleto-pdf", {}],
  ["cortar-paginas-por-la-mitad", {}],
  ["imprimir-pdf", {}],
  ["marcadores-pdf", {}],
];

describe("PDF raros en todas las herramientas de PDF", () => {
  for (const [slug, extra] of PDF_TOOLS) {
    const run = (file: InFile) => () => runClientTool(slug, [file], { ...defaults(slug), ...extra });

    it(`${slug}: vacío, PNG con extensión .pdf, cortado y sin páginas dicen qué pasa y con qué archivo`, async () => {
      expect(await failure(run({ name: "vacio.pdf", bytes: new Uint8Array() })), "vacío").toEqual({
        code: "CORRUPT_FILE",
        detail: "file_empty:vacio.pdf",
      });
      expect(await failure(run({ name: "foto.pdf", bytes: b64(PNG_30x30) })), "PNG").toEqual({
        code: "UNSUPPORTED_FORMAT",
        detail: "wrong_type:PNG>foto.pdf",
      });
      // Antes: «Algo ha fallado» en unir-pdf, una tarea que no acababa en dividir-pdf y un PDF vacío en las demás.
      expect(await failure(run(await truncated("cortado.pdf"))), "cortado").toEqual({
        code: "CORRUPT_FILE",
        detail: "pdf_no_pages:cortado.pdf",
      });
      expect(await failure(run(await zeroPages("cero.pdf"))), "sin páginas").toEqual({
        code: "CORRUPT_FILE",
        detail: "pdf_no_pages:cero.pdf",
      });
    });
  }

  it("un PDF que pdf-lib no entiende es pdf_damaged con su nombre (era solo el nombre, sin texto)", async () => {
    const bytes = new TextEncoder().encode("%PDF-1.7\n1 0 obj << /Type /Catalog >> basura\n");
    expect(await failure(() => loadPdf({ name: "roto.pdf", bytes }))).toEqual({
      code: "CORRUPT_FILE",
      detail: "pdf_damaged:roto.pdf",
    });
  });

  it("con contraseña de apertura la pide con el nombre del archivo; con solo permisos se abre", async () => {
    const make = async (userPassword: string) => {
      const doc = await PDFDocument.load((await makePdf("x.pdf", 2)).bytes);
      doc.encrypt({ userPassword, ownerPassword: "dueno", permissions: { printing: false, modifying: false } });
      return doc.save();
    };
    const locked = { name: "c.pdf", bytes: await make("abrir") };
    expect(await failure(() => runClientTool("girar-pdf", [locked], {}))).toEqual({
      code: "PASSWORD_REQUIRED",
      detail: "c.pdf",
    });
    const res = await runClientTool("extraer-paginas-pdf", [{ name: "p.pdf", bytes: await make("") }], {
      ...defaults("extraer-paginas-pdf"),
    });
    expect(res.outputs).toHaveLength(1);
  });

  it("la marca de agua: la imagen sola pide el PDF y una imagen cortada dice cuál", async () => {
    const png = b64(PNG_30x30);
    expect(
      await failure(() =>
        runClientTool("marca-de-agua-pdf", [{ name: "logo.png", bytes: png }], defaults("marca-de-agua-pdf")),
      ),
    ).toEqual({ code: "TOO_MANY_FILES", detail: "watermark_pdf" });
    const cut = { name: "logo.png", bytes: png.subarray(0, 60) };
    const pdf = await makePdf("m.pdf", 1);
    expect(
      await failure(() =>
        runClientTool("marca-de-agua-pdf", [pdf, cut], {
          ...defaults("marca-de-agua-pdf"),
          tipo: "imagen",
        }),
      ),
    ).toEqual({ code: "CORRUPT_FILE", detail: "file_damaged:logo.png" });
  });
});

describe("tipo real y archivos vacíos antes de abrir nada", () => {
  it("un PDF con extensión de imagen y un ZIP con extensión .pdf", () => {
    const pdf = new TextEncoder().encode("%PDF-1.7\n");
    expect(() => checkInputs([{ name: "foto.png", bytes: pdf }])).toThrow(
      expect.objectContaining({ code: "UNSUPPORTED_FORMAT", message: "wrong_type:PDF>foto.png" }),
    );
    const zip = new Uint8Array([0x50, 0x4b, 3, 4, 20, 0, 0, 0]);
    expect(() => checkInputs([{ name: "doc.pdf", bytes: zip }])).toThrow(
      expect.objectContaining({ message: "wrong_type:ZIP>doc.pdf" }),
    );
  });

  it("deja pasar lo que se puede abrir: un PNG llamado .jpg, basura antes de «%PDF-» y formatos de texto", () => {
    expect(() => checkInputs([{ name: "foto.jpg", bytes: b64(PNG_30x30) }])).not.toThrow();
    const junk = new TextEncoder().encode("\r\n\r\nbasura%PDF-1.4\n");
    expect(() => checkInputs([{ name: "a.pdf", bytes: junk }])).not.toThrow();
    expect(() => checkInputs([{ name: "d.mmd", bytes: new TextEncoder().encode("graph TD; A-->B") }])).not.toThrow();
  });

  it("jpg-a-pdf y la marca de agua leen la imagen por su contenido: un PNG llamado .jpg ya no es «archivo dañado»", async () => {
    const png = { name: "foto.jpg", bytes: b64(PNG_30x30) };
    const res = await runClientTool("jpg-a-pdf", [png], defaults("jpg-a-pdf"));
    expect((await PDFDocument.load(res.outputs[0].bytes)).getPageCount()).toBe(1);
    const pdf = await makePdf("m.pdf", 1);
    const stamped = await runClientTool("marca-de-agua-pdf", [pdf, png], {
      ...defaults("marca-de-agua-pdf"),
      tipo: "imagen",
    });
    expect(stamped.outputs).toHaveLength(1);
  });

  it("un archivo vacío de cualquier tipo", () => {
    for (const name of ["a.png", "a.mmd", "a.glb"])
      expect(() => checkInputs([{ name, bytes: new Uint8Array() }])).toThrow(
        expect.objectContaining({ code: "CORRUPT_FILE", message: `file_empty:${name}` }),
      );
  });

  it("leer-codigo-qr decide por el contenido: una foto llamada .pdf no se rechaza por la extensión", () => {
    const photo = { name: "foto.pdf", bytes: b64(PNG_30x30) };
    expect(() => checkInputs([photo])).toThrow(expect.objectContaining({ message: "wrong_type:PNG>foto.pdf" }));
    expect(() => checkInputs([photo], true)).not.toThrow();
    expect(() => checkInputs([{ name: "v.pdf", bytes: new Uint8Array() }], true)).toThrow(
      expect.objectContaining({ message: "file_empty:v.pdf" }),
    );
  });
});

describe("imágenes enormes: se rechazan por la cabecera, sin decodificarlas", () => {
  it("lee el tamaño de PNG, JPEG, WebP, GIF y BMP", () => {
    expect(imageSize(b64(PNG_30x30))).toEqual({ width: 30, height: 30 });
    expect(imageSize(b64(JPEG_40x20))).toEqual({ width: 40, height: 20 });
    expect(imageSize(b64(WEBP_EXIF))).toEqual({ width: 8, height: 8 });
    const gif = new Uint8Array([...new TextEncoder().encode("GIF89a"), 0x20, 0x4e, 0x10, 0x27, 0, 0, 0]);
    expect(imageSize(gif)).toEqual({ width: 20000, height: 10000 });
    const bmp = new Uint8Array(30);
    bmp.set([0x42, 0x4d]);
    new DataView(bmp.buffer).setInt32(18, 300, true);
    new DataView(bmp.buffer).setInt32(22, -200, true); // de arriba abajo
    expect(imageSize(bmp)).toEqual({ width: 300, height: 200 });
    expect(imageSize(new Uint8Array([1, 2, 3, 4, 5]))).toBeNull();
  });

  it("20 000 × 20 000: image_pixels con los megapíxeles y el máximo", () => {
    expect(() => checkImagePixels({ name: "e.png", bytes: pngHeader(20000, 20000) })).toThrow(
      expect.objectContaining({ code: "LIMIT_EXCEEDED", message: "image_pixels:400>100" }),
    );
    expect(() => checkImagePixels({ name: "ok.png", bytes: pngHeader(8000, 6000) })).not.toThrow();
  });

  it("el códec y toPng no llegan a decodificarla", async () => {
    const decoded: string[] = [];
    const codec: ImageCodec = {
      async decode(file) {
        decoded.push(file.name);
        return { width: 1, height: 1, source: null };
      },
      async encode() {
        return new Uint8Array();
      },
    };
    const huge = { name: "enorme.png", bytes: pngHeader(20000, 20000) };
    await expect(guardCodec(codec).decode(huge)).rejects.toMatchObject({ message: "image_pixels:400>100" });
    // Las de convertir tienen su máximo de 50 MP, también antes de decodificar.
    expect(await failure(() => runClientTool("png-a-jpg", [huge], defaults("png-a-jpg"), { codec }))).toEqual({
      code: "LIMIT_EXCEEDED",
      detail: "image_pixels:400>100",
    });
    expect(
      await failure(() => runClientTool("convertir-imagen", [huge], defaults("convertir-imagen"), { codec })),
    ).toEqual({ code: "LIMIT_EXCEEDED", detail: "image_pixels:400>50" });
    const toPng = async (file: InFile) => {
      decoded.push(file.name);
      return file.bytes;
    };
    expect(await failure(() => runClientTool("png-a-pdf", [huge], defaults("png-a-pdf"), { toPng }))).toEqual({
      code: "LIMIT_EXCEEDED",
      detail: "image_pixels:400>100",
    });
    expect(decoded).toEqual([]);
    // redimensionar-imagen, a la que se manda a quien tiene una imagen enorme, sí la abre (hasta 400 MP).
    const resized = await runClientTool(
      "redimensionar-imagen",
      [huge],
      { ...defaults("redimensionar-imagen"), modo: "porcentaje", porcentaje: 10 },
      { codec },
    );
    expect(decoded).toEqual(["enorme.png"]);
    expect(resized.outputs).toHaveLength(1);
  });
});

describe("PDFium: nombre en el error y PDF sin páginas", () => {
  const doc = (pageCount: number, closed: string[]): RenderDoc => ({
    pageCount,
    pageSize: () => ({ width: 400, height: 500 }),
    async render(): Promise<Raster> {
      throw new Error("no debería renderizar");
    },
    close: () => closed.push("cerrado"),
  });

  it("dañado, con contraseña y sin páginas", async () => {
    const file = { name: "a.pdf", bytes: new Uint8Array([1]) };
    const throwing = (code: string) => ({
      open: async () => {
        throw new ToolError(code);
      },
    });
    expect(await failure(() => openPdfFile(throwing("CORRUPT_FILE"), file))).toEqual({
      code: "CORRUPT_FILE",
      detail: "pdf_damaged:a.pdf",
    });
    expect(await failure(() => openPdfFile(throwing("PASSWORD_REQUIRED"), file))).toEqual({
      code: "PASSWORD_REQUIRED",
      detail: "a.pdf",
    });
    const closed: string[] = [];
    expect(await failure(() => openPdfFile({ open: async () => doc(0, closed) }, file))).toEqual({
      code: "CORRUPT_FILE",
      detail: "pdf_no_pages:a.pdf",
    });
    expect(closed).toEqual(["cerrado"]);
  });

  it("un formulario XFA dinámico no se convierte en la imagen de «Please wait…» (D-410)", async () => {
    const pdf = await PDFDocument.create();
    pdf.addPage();
    pdf.catalog.set(PDFName.of("NeedsRendering"), pdf.context.obj(true));
    const xfa = pdf.context.register(pdf.context.flateStream("<template/>"));
    const fields: string[] = [];
    pdf.catalog.set(PDFName.of("AcroForm"), pdf.context.obj({ Fields: fields, XFA: xfa }));
    const file = { name: "visado.pdf", bytes: await pdf.save({ updateFieldAppearances: false }) };
    const expected = { code: "UNSUPPORTED_FORMAT", detail: "xfa_dynamic:visado.pdf" };
    expect(await failure(async () => openPdfFile(nodeRenderer, file))).toEqual(expected);
    expect(await failure(() => runClientTool("girar-pdf", [file], { angulo: "90", paginas: "" }))).toEqual(expected);
  });

  it("«una sola imagen» con 600 páginas se rechaza antes de renderizarlas (eran unos 2 GB en memoria)", async () => {
    const closed: string[] = [];
    const renderer = { open: async () => doc(600, closed) };
    const pdf = { name: "largo.pdf", bytes: new TextEncoder().encode("%PDF-1.7\n") };
    const encoder = async () => new Uint8Array();
    expect(
      await failure(() =>
        runClientTool(
          "pdf-a-png",
          [pdf],
          { ...defaults("pdf-a-png"), salida: "una_sola", dpi: 150 },
          { renderer, encoder },
        ),
      ),
    ).toMatchObject({ code: "LIMIT_EXCEEDED", detail: expect.stringMatching(/^stack_pixels:\d+>50$/) });
    expect(closed).toEqual(["cerrado"]);
  });
});

describe("nombres de los resultados", () => {
  it("sin caracteres que Windows no admite, sin puntos ni espacios al final y con 200 bytes como mucho", () => {
    expect(stem('informe: "final" <v2>?.pdf')).toBe("informe_ _final_ _v2__");
    expect(stem("acta. .pdf")).toBe("acta");
    expect(stem("tab\tnueva\nlínea.pdf")).toBe("tab_nueva_línea");
    const bytes = (text: string) => new TextEncoder().encode(text).length;
    // 10 emoji de 4 bytes y 160 equis: 200 bytes.
    const cut = stem(`${"📄".repeat(10)}${"x".repeat(300)}.pdf`);
    expect(cut).toBe(`${"📄".repeat(10)}${"x".repeat(160)}`);
    // Un emoji que no cabe entero se queda fuera: no se parte por la mitad.
    expect(stem(`${"x".repeat(198)}📄📄.pdf`)).toBe("x".repeat(198));
    expect(bytes(stem(`${"ñ".repeat(300)}.pdf`))).toBe(200);
    expect(stem("....pdf")).toBe("archivo");
  });

  it("un resultado con un nombre de más de 200 caracteres y emoji cabe en un nombre de archivo", async () => {
    const file = await makePdf(`📄 informe ${"x".repeat(250)}.pdf`, 2);
    const res = await runClientTool("girar-pdf", [file], defaults("girar-pdf"));
    expect(res.outputs[0].name).toBe(`${stem(file.name)}.pdf`);
    expect(res.outputs[0].name.startsWith("📄 informe xxx")).toBe(true);
    expect(new TextEncoder().encode(res.outputs[0].name).length).toBeLessThanOrEqual(255);
  });
});
