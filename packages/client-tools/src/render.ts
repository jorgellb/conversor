// pdf-a-jpg, pdf-a-png y pdf-a-imagenes en el navegador (A.9): PDFium renderiza y aquí se decide el resto.
import {
  MIME,
  ToolError,
  foreignLock,
  stem,
  zipOutputs,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { setJpegDpi, setPngDpi } from "./dpi";
import { parsePageRanges } from "./ranges";
import { megapixels } from "./rasters";

export interface PdfAImagenesOptions {
  formato: "jpg" | "png" | "webp";
  color: "color" | "gris" | "bn";
  dpi: number;
  calidad: number;
  paginas: string;
  salida: "una_por_pagina" | "una_sola";
  organizacion: "carpeta_por_archivo" | "todas_juntas";
}

/** Imagen RGBA en memoria. */
export interface Raster {
  width: number;
  height: number;
  data: Uint8ClampedArray;
}

export interface RenderDoc {
  pageCount: number;
  /** Formulario XFA dinámico: su única página dice «Please wait…» (D-410). */
  dynamicXfa?: boolean;
  /** Tamaño en puntos tal y como se ve la página. */
  pageSize(index: number): { width: number; height: number };
  render(index: number, scale: number): Promise<Raster>;
  close(): void;
}

export interface PdfRenderer {
  open(bytes: Uint8Array, password?: string): Promise<RenderDoc>;
}

export type Encoder = (img: Raster, format: "jpg" | "png" | "webp", quality: number) => Promise<Uint8Array>;

/**
 * Abre con PDFium un archivo de la persona. Los errores llevan su nombre: el de la contraseña permite a la interfaz
 * pedirla (D-17) y el de un archivo dañado dice cuál es (`pdf_damaged:nombre`). Un PDF sin páginas es un archivo
 * dañado: antes pdf-a-jpg devolvía un ZIP vacío y el lector, una página en blanco.
 */
export async function openPdfFile<D extends RenderDoc>(
  renderer: { open(bytes: Uint8Array, password?: string): Promise<D> },
  file: InFile,
  password?: string,
): Promise<D> {
  let doc: D;
  try {
    doc = await renderer.open(file.bytes, password);
  } catch (err) {
    if (!(err instanceof ToolError)) throw err;
    if (foreignLock(file.bytes)) throw new ToolError("UNSUPPORTED_FORMAT", `pdf_certificate:${file.name}`);
    if (err.code === "CORRUPT_FILE") throw new ToolError("CORRUPT_FILE", `pdf_damaged:${file.name}`);
    if (err.code === "PASSWORD_REQUIRED" || err.code === "WRONG_PASSWORD") throw new ToolError(err.code, file.name);
    throw err;
  }
  if (!doc.pageCount) {
    doc.close();
    throw new ToolError("CORRUPT_FILE", `pdf_no_pages:${file.name}`);
  }
  if (doc.dynamicXfa) {
    doc.close();
    throw new ToolError("UNSUPPORTED_FORMAT", `xfa_dynamic:${file.name}`);
  }
  return doc;
}

/** El lado que admiten WebP y el lienzo de Safari; solo llegan a él las páginas muy alargadas (un tique, una pancarta). */
const MAX_SIDE = 16_383;

/** Escala para los DPI pedidos sin pasar del límite de píxeles por página (12.3) ni del lado máximo. */
export function renderScale(size: { width: number; height: number }, dpi: number, maxPixels: number): number {
  const scale = dpi / 72;
  const pixels = size.width * scale * size.height * scale;
  const fits = pixels > maxPixels ? scale * Math.sqrt(maxPixels / pixels) : scale;
  return Math.min(fits, (MAX_SIDE - 1) / Math.max(size.width, size.height, 1));
}

/** Con los ppp de verdad dentro del archivo: sin ellos, una página a 300 ppp se colocaba o se imprimía cuatro veces mayor. */
const withDpi = (bytes: Uint8Array, format: string, dpi: number): Uint8Array =>
  format === "jpg" ? setJpegDpi(bytes, dpi) : format === "png" ? setPngDpi(bytes, dpi) : bytes;

export function toGray(img: Raster, threshold?: number): Raster {
  const out = new Uint8ClampedArray(img.data.length);
  for (let i = 0; i < img.data.length; i += 4) {
    // Luma BT.601 sobre fondo blanco para los píxeles transparentes.
    const a = img.data[i + 3] / 255;
    const r = img.data[i] * a + 255 * (1 - a);
    const g = img.data[i + 1] * a + 255 * (1 - a);
    const b = img.data[i + 2] * a + 255 * (1 - a);
    let y = 0.299 * r + 0.587 * g + 0.114 * b;
    if (threshold !== undefined) y = y >= threshold ? 255 : 0;
    out[i] = out[i + 1] = out[i + 2] = y;
    out[i + 3] = 255;
  }
  return { width: img.width, height: img.height, data: out };
}

/** «Una sola imagen» de `width` × `height` que no cabe: `stack_pixels:900>50` (megapíxeles y máximo). */
function checkStack(width: number, height: number, maxPixels: number): void {
  if (width * height > maxPixels)
    throw new ToolError("LIMIT_EXCEEDED", `stack_pixels:${megapixels(width, height, maxPixels)}`);
}

/** Une varias páginas en vertical, centradas y con fondo blanco («una sola imagen»). */
export function stack(images: Raster[], maxPixels: number): Raster {
  const width = Math.max(...images.map((i) => i.width));
  const height = images.reduce((n, i) => n + i.height, 0);
  checkStack(width, height, maxPixels);
  const data = new Uint8ClampedArray(width * height * 4).fill(255);
  let top = 0;
  for (const img of images) {
    const left = Math.floor((width - img.width) / 2);
    for (let row = 0; row < img.height; row += 1) {
      data.set(img.data.subarray(row * img.width * 4, (row + 1) * img.width * 4), ((top + row) * width + left) * 4);
    }
    top += img.height;
  }
  return { width, height, data };
}

export async function pdfAImagenes(
  files: InFile[],
  o: PdfAImagenesOptions,
  renderer: PdfRenderer,
  encode: Encoder,
  maxPixels: number,
  progress?: Progress,
  passwords: Record<string, string> = {},
): Promise<ToolResult> {
  const format = o.color === "bn" ? "png" : o.formato;
  const images: OutFile[] = [];
  const many = files.length > 1;
  for (const [fileIndex, file] of files.entries()) {
    const doc = await openPdfFile(renderer, file, passwords[file.name]);
    try {
      const indices = parsePageRanges(o.paginas, doc.pageCount);
      if (o.salida === "una_sola") {
        // Antes de renderizar: con 600 páginas se guardaban todas en memoria (unos 2 GB) para rechazarlas al final.
        const sizes = indices.map((i) => {
          const size = doc.pageSize(i);
          const scale = renderScale(size, o.dpi, maxPixels);
          return { width: Math.round(size.width * scale), height: Math.round(size.height * scale) };
        });
        checkStack(
          Math.max(...sizes.map((s) => s.width)),
          sizes.reduce((n, s) => n + s.height, 0),
          maxPixels,
        );
      }
      const rendered: Raster[] = [];
      let dpi: number = o.dpi;
      for (const [n, i] of indices.entries()) {
        const scale = renderScale(doc.pageSize(i), o.dpi, maxPixels);
        dpi = scale * 72;
        let img = await doc.render(i, scale);
        if (o.color === "gris") img = toGray(img);
        if (o.color === "bn") img = toGray(img, 128);
        if (o.salida === "una_sola") {
          rendered.push(img);
        } else {
          const name = `${stem(file.name)}-${i + 1}.${format}`;
          const path = many && o.organizacion === "carpeta_por_archivo" ? `${stem(file.name)}/${name}` : name;
          images.push({
            name: path,
            bytes: withDpi(await encode(img, format, o.calidad), format, dpi),
            mime: MIME[format],
          });
        }
        progress?.((fileIndex + (n + 1) / indices.length) / files.length);
      }
      if (o.salida === "una_sola") {
        const name = `${stem(file.name)}.${format}`;
        const sheet = await encode(stack(rendered, maxPixels), format, o.calidad);
        images.push({ name, bytes: withDpi(sheet, format, dpi), mime: MIME[format] });
      }
    } finally {
      doc.close();
    }
  }
  if (images.length === 1)
    return { outputs: [{ ...images[0], name: images[0].name.split("/").pop() ?? images[0].name }], notes: [] };
  const zipName = files.length === 1 ? `${stem(files[0].name)}-imagenes.zip` : "imagenes.zip";
  return { outputs: [zipOutputs(images, zipName)], notes: [] };
}
