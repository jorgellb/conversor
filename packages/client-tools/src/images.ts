// imagenes-a-pdf, jpg-a-pdf y png-a-pdf en el navegador (A.1): los JPEG se incrustan sin recomprimir.
import {
  PDFDocument,
  clip,
  degrees,
  endPath,
  popGraphicsState,
  pushGraphicsState,
  rectangle,
  type PDFImage,
} from "@cantoo/pdf-lib";

import {
  MM_TO_PT,
  PAPER_MM,
  ToolError,
  derivedName,
  extOf,
  pdfOut,
  savePdf,
  stem,
  withBatchZip,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { exifOrientation, extractExif } from "./exif";
import { imageDpi } from "./dpi";
import { embedJpeg, embedPhoto, embedPng } from "./incrustar";
import type { ImageCodec } from "./imagetools";
import { checkImagePixels } from "./inputs";
import { isAnimated, isWebpPhoto, sniffImage } from "./sniff";
import { addOutline } from "./pdfutil";
import { notesFor, type Locale } from "./notes";

export interface ImagenesAPdfOptions {
  tamano_pagina: string;
  /** Sin decirlo, los que lleva la imagen y, si no los dice, 150. */
  dpi: number | null;
  ancho: number;
  alto: number;
  unidad: "mm" | "in";
  orientacion: "auto" | "vertical" | "horizontal";
  margen: string;
  margen_personalizado: number;
  unir: boolean;
  marcadores: boolean;
  ajuste: "encajar" | "rellenar" | "tamano_real";
}

/** Convierte a PNG los formatos que pdf-lib no incrusta (WEBP, GIF, BMP); en el navegador usa un lienzo. */
export type ToPng = (file: InFile) => Promise<Uint8Array>;

/** Con esta calidad no se nota, y una foto WEBP ocupa en el PDF la cuarta parte que en PNG (D-434). */
const PHOTO_QUALITY = 0.95;

/** Lo que no cabe tal cual en un PDF: una foto WEBP, que ya perdió calidad al guardarse, a JPG; lo demás, a PNG sin pérdida. */
export async function toEmbeddable(file: InFile, toPng: ToPng, codec?: ImageCodec): Promise<Uint8Array> {
  if (!codec || !isWebpPhoto(file.bytes)) return toPng(file);
  const img = await codec.decode(file);
  try {
    return await codec.encode(img, { width: img.width, height: img.height, format: "jpg", quality: PHOTO_QUALITY });
  } finally {
    codec.close?.(img);
  }
}

const NATIVE = new Set(["jpg", "png"]);
const ACTUAL_SIZE_DPI = 96;
const DEFAULT_DPI = 150;

function unit(o: ImagenesAPdfOptions): number {
  return o.unidad === "in" ? 72 : MM_TO_PT;
}

function marginPt(o: ImagenesAPdfOptions): number {
  return o.margen === "personalizado" ? (o.margen_personalizado || 0) * unit(o) : Number(o.margen || 0) * MM_TO_PT;
}

/**
 * Lo que mide la imagen de verdad, en puntos y ya derecha, según sus propios ppp. Los de un fax son distintos a lo ancho y a lo
 * alto: con los mismos en los dos lados salía aplastado.
 */
function naturalSize(o: ImagenesAPdfOptions, file: InFile, w: number, h: number, turned: boolean): [number, number] {
  const fitted = o.tamano_pagina === "segun_imagen";
  const own = fitted && o.dpi ? null : imageDpi(file.bytes);
  const [x, y] = own ?? Array(2).fill(fitted ? o.dpi || DEFAULT_DPI : ACTUAL_SIZE_DPI);
  return turned ? [(w / y) * 72, (h / x) * 72] : [(w / x) * 72, (h / y) * 72];
}

/** Tamaño de página en puntos para una imagen ya orientada que mide w × h puntos. */
export function pageSizeFor(o: ImagenesAPdfOptions, w: number, h: number): [number, number] {
  let pw: number;
  let ph: number;
  if (o.tamano_pagina === "segun_imagen") {
    const m = marginPt(o);
    return [w + 2 * m, h + 2 * m];
  }
  if (o.tamano_pagina === "personalizado") {
    pw = o.ancho * unit(o);
    ph = o.alto * unit(o);
  } else {
    const paper = PAPER_MM[o.tamano_pagina];
    if (!paper) throw new ToolError("INVALID_OPTIONS", `Papel no válido: ${o.tamano_pagina}`);
    pw = paper[0] * MM_TO_PT;
    ph = paper[1] * MM_TO_PT;
  }
  const landscape = o.orientacion === "horizontal" || (o.orientacion === "auto" && w > h);
  if (landscape !== pw > ph) [pw, ph] = [ph, pw];
  return [pw, ph];
}

/** Rectángulo de la imagen en la página según el ajuste (encajar, rellenar recortando o tamaño real). */
export function placement(o: ImagenesAPdfOptions, page: [number, number], w: number, h: number) {
  const m = marginPt(o);
  const areaW = Math.max(1, page[0] - 2 * m);
  const areaH = Math.max(1, page[1] - 2 * m);
  let scale: number;
  if (o.tamano_pagina === "segun_imagen") scale = 1;
  else if (o.ajuste === "rellenar") scale = Math.max(areaW / w, areaH / h);
  else if (o.ajuste === "tamano_real") scale = Math.min(1, areaW / w, areaH / h);
  else scale = Math.min(areaW / w, areaH / h);
  const dw = w * scale;
  const dh = h * scale;
  return {
    x: m + (areaW - dw) / 2,
    y: m + (areaH - dh) / 2,
    width: dw,
    height: dh,
    clip: { x: m, y: m, width: areaW, height: areaH },
  };
}

const MIRRORED = new Set([2, 4, 5, 7]);

async function embed(
  doc: PDFDocument,
  file: InFile,
  toPng?: ToPng,
  codec?: ImageCodec,
): Promise<{ image: PDFImage; orientation: number }> {
  // Por el contenido y no por la extensión: un PNG llamado .jpg salía como «archivo dañado».
  const ext = sniffImage(file.bytes) ?? extOf(file.name);
  try {
    if (ext === "jpg") {
      const orientation = exifOrientation(extractExif(file.bytes));
      if (toPng && MIRRORED.has(orientation)) return { image: await embedPng(doc, await toPng(file)), orientation: 1 };
      return { image: await embedJpeg(doc, file.bytes), orientation };
    }
    // Un PNG se descomprime entero para comprobarlo: con 20 000 × 20 000, 1,6 GB y la pestaña sin memoria.
    if (ext === "png") {
      checkImagePixels(file);
      return { image: await embedPng(doc, file.bytes), orientation: 1 };
    }
  } catch (err) {
    if (err instanceof ToolError) throw err;
    // Con el nombre y su texto: entre varias fotos, dice cuál está dañada.
    throw new ToolError("CORRUPT_FILE", `file_damaged:${file.name}`);
  }
  if (!toPng) throw new ToolError("UNSUPPORTED_FORMAT", file.name);
  // Ya derecha y en JPG o PNG.
  return { image: await embedPhoto(doc, await toEmbeddable(file, toPng, codec)), orientation: 1 };
}

async function addImagePage(
  doc: PDFDocument,
  file: InFile,
  o: ImagenesAPdfOptions,
  toPng?: ToPng,
  codec?: ImageCodec,
): Promise<void> {
  const { image, orientation } = await embed(doc, file, toPng, codec);
  // Orientación EXIF 6 y 8: la foto se ve girada 90°; 3: 180°. Las variantes con espejo (2, 4, 5 y 7) pasan por el lienzo.
  const quarter = orientation === 6 || orientation === 8;
  const pixels = quarter ? [image.height, image.width] : [image.width, image.height];
  const [w, h] = naturalSize(o, file, pixels[0], pixels[1], quarter);
  const size = pageSizeFor(o, w, h);
  const page = doc.addPage(size);
  const p = placement(o, size, w, h);
  const needsClip = o.ajuste === "rellenar" && o.tamano_pagina !== "segun_imagen";
  const draw = () => {
    if (orientation === 6) {
      page.drawImage(image, { x: p.x, y: p.y + p.height, width: p.height, height: p.width, rotate: degrees(-90) });
    } else if (orientation === 8) {
      page.drawImage(image, { x: p.x + p.width, y: p.y, width: p.height, height: p.width, rotate: degrees(90) });
    } else if (orientation === 3) {
      page.drawImage(image, {
        x: p.x + p.width,
        y: p.y + p.height,
        width: p.width,
        height: p.height,
        rotate: degrees(180),
      });
    } else {
      page.drawImage(image, { x: p.x, y: p.y, width: p.width, height: p.height });
    }
  };
  if (needsClip) {
    // «Rellenar recortando»: lo que sobresale del área útil se recorta.
    page.pushOperators(
      pushGraphicsState(),
      rectangle(p.clip.x, p.clip.y, p.clip.width, p.clip.height),
      clip(),
      endPath(),
    );
    draw();
    page.pushOperators(popGraphicsState());
  } else {
    draw();
  }
}

export async function imagenesAPdf(
  files: InFile[],
  o: ImagenesAPdfOptions,
  toPng?: ToPng,
  progress?: Progress,
  locale?: Locale,
  codec?: ImageCodec,
): Promise<ToolResult> {
  if (!files.length) throw new ToolError("TOO_MANY_FILES", "Hacen falta imágenes");
  const outputs: OutFile[] = [];
  if (o.unir) {
    const doc = await PDFDocument.create();
    for (const [i, file] of files.entries()) {
      await addImagePage(doc, file, o, toPng, codec);
      progress?.((i + 1) / files.length);
    }
    if (o.marcadores)
      addOutline(
        doc,
        files.map((f, i) => ({ title: stem(f.name), pageIndex: i })),
      );
    const name = files.length === 1 ? derivedName(files[0].name, "", "pdf") : "imagenes.pdf";
    outputs.push(pdfOut(name, await savePdf(doc)));
  } else {
    for (const [i, file] of files.entries()) {
      const doc = await PDFDocument.create();
      await addImagePage(doc, file, o, toPng, codec);
      outputs.push(pdfOut(derivedName(file.name, "", "pdf"), await savePdf(doc)));
      progress?.((i + 1) / files.length);
    }
  }
  const t = notesFor(locale);
  const notes: string[] = [];
  const converted = files.filter((f) => !NATIVE.has(sniffImage(f.bytes) ?? extOf(f.name)));
  if (codec && converted.some((f) => isWebpPhoto(f.bytes))) notes.push(t.photosToJpg);
  if (converted.some((f) => !codec || !isWebpPhoto(f.bytes))) notes.push(t.imagesToPng);
  for (const f of files) if (isAnimated(f.bytes)) notes.push(t.firstFrame(f.name));
  return { outputs: withBatchZip(outputs, "imagenes-pdf.zip"), notes };
}
