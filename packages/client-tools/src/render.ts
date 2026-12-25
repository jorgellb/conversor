// pdf-a-jpg, pdf-a-png y pdf-a-imagenes en el navegador (A.9): PDFium renderiza y aquí se decide el resto.
import { encodeBits, pageBits, type Plane } from "./blancoynegro";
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
import { WEBP_SIDE, megapixels } from "./rasters";

export interface PdfAImagenesOptions {
  formato: "jpg" | "png" | "webp";
  color: "color" | "gris" | "bn";
  /** Vacío: 300 en blanco y negro (o 144 si «una sola imagen» no cabe) y 144 en lo demás. */
  dpi: number | null;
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
const MAX_SIDE = WEBP_SIDE;
/** El lado de «una sola imagen» en JPG y PNG que escriben los tres motores con su lienzo; el servidor llega a más. */
const CANVAS_SIDE = 32_767;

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

export function toGray(img: Raster): Raster {
  const out = new Uint8ClampedArray(img.data.length);
  for (let i = 0; i < img.data.length; i += 4) {
    // Luma BT.601 sobre fondo blanco para los píxeles transparentes.
    const a = img.data[i + 3] / 255;
    const r = img.data[i] * a + 255 * (1 - a);
    const g = img.data[i + 1] * a + 255 * (1 - a);
    const b = img.data[i + 2] * a + 255 * (1 - a);
    out[i] = out[i + 1] = out[i + 2] = 0.299 * r + 0.587 * g + 0.114 * b;
    out[i + 3] = 255;
  }
  return { width: img.width, height: img.height, data: out };
}

/** Lo que mide como mucho de alto «una sola imagen»: en blanco y negro el PNG no pasa por el lienzo. */
const stackSide = (o: Pick<PdfAImagenesOptions, "color" | "formato">): number =>
  o.color === "bn" ? Infinity : o.formato === "webp" ? WEBP_SIDE : CANVAS_SIDE;

/** «Una sola imagen» de `width` × `height` que no cabe: `stack_pixels:900>50` (megapíxeles y máximo). */
function checkStack(width: number, height: number, maxPixels: number): void {
  if (width * height > maxPixels)
    throw new ToolError("LIMIT_EXCEEDED", `stack_pixels:${megapixels(width, height, maxPixels)}`);
}

/** Une varias páginas en vertical, centradas y con fondo blanco («una sola imagen»). Vale para las de un byte por punto. */
export function stack<T extends Raster | Plane>(images: T[], maxPixels: number): T {
  const width = Math.max(...images.map((i) => i.width));
  const height = images.reduce((n, i) => n + i.height, 0);
  checkStack(width, height, maxPixels);
  const size = images[0].data instanceof Uint8ClampedArray ? 4 : 1;
  const data = size === 4 ? new Uint8ClampedArray(width * height * 4) : new Uint8Array(width * height);
  data.fill(255);
  let top = 0;
  for (const img of images) {
    const left = Math.floor((width - img.width) / 2);
    const line = img.width * size;
    for (let row = 0; row < img.height; row += 1)
      data.set(img.data.subarray(row * line, (row + 1) * line), ((top + row) * width + left) * size);
    top += img.height;
  }
  return { width, height, data } as T;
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
  const dpis = o.dpi ? [o.dpi] : o.color === "bn" ? [300, 144] : [144];
  const save = async (img: Raster | Plane, dpi: number) =>
    withDpi(
      img.data instanceof Uint8ClampedArray ? await encode(img as Raster, format, o.calidad) : encodeBits(img as Plane),
      format,
      dpi,
    );
  const images: OutFile[] = [];
  const many = files.length > 1;
  for (const [fileIndex, file] of files.entries()) {
    const doc = await openPdfFile(renderer, file, passwords[file.name]);
    try {
      const indices = parsePageRanges(o.paginas, doc.pageCount);
      let [wanted] = dpis;
      if (o.salida === "una_sola") {
        // Antes de renderizar: con 600 páginas se guardaban todas en memoria (unos 2 GB) para rechazarlas al final.
        const sheet = (dpi: number) => {
          let [width, height] = [0, 0];
          for (const i of indices) {
            const size = doc.pageSize(i);
            const scale = renderScale(size, dpi, maxPixels);
            width = Math.max(width, Math.round(size.width * scale));
            height += Math.round(size.height * scale);
          }
          return { width, height };
        };
        wanted = dpis.find((dpi) => sheet(dpi).width * sheet(dpi).height <= maxPixels) ?? dpis[dpis.length - 1];
        const { width, height } = sheet(wanted);
        // En WEBP, Chrome recortaba la tira a este lado sin avisar: faltaban las últimas páginas (D-440).
        if (height > stackSide(o)) throw new ToolError("LIMIT_EXCEEDED", `stack_side:${height}>${stackSide(o)}`);
        checkStack(width, height, maxPixels);
      }
      const rendered: (Raster | Plane)[] = [];
      let dpi = wanted;
      for (const [n, i] of indices.entries()) {
        const scale = renderScale(doc.pageSize(i), wanted, maxPixels);
        dpi = scale * 72;
        const page = await doc.render(i, scale);
        const img = o.color === "gris" ? toGray(page) : o.color === "bn" ? pageBits(page, dpi) : page;
        if (o.salida === "una_sola") {
          rendered.push(img);
        } else {
          const name = `${stem(file.name)}-${i + 1}.${format}`;
          const path = many && o.organizacion === "carpeta_por_archivo" ? `${stem(file.name)}/${name}` : name;
          images.push({
            name: path,
            bytes: await save(img, dpi),
            mime: MIME[format],
          });
        }
        progress?.((fileIndex + (n + 1) / indices.length) / files.length);
      }
      if (o.salida === "una_sola") {
        const name = `${stem(file.name)}.${format}`;
        images.push({ name, bytes: await save(stack(rendered, maxPixels), dpi), mime: MIME[format] });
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
