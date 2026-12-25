// F2 en el navegador (A.4): cortar-paginas-por-la-mitad, imprimir-pdf y montar-pdf.
import { addPages, copyPages } from "./copypages";
import { attachmentCount, copyOutline, keepDocument, keepSharedLanguage, writeOutline } from "./documento";
import { keepStructure, marked, type OwnElement } from "./etiquetas";
import type { PageCopy } from "./objetos";
import { PDFDocument, PDFName, PDFNumber, degrees, type PDFPage } from "@cantoo/pdf-lib";

import { bookletOrder } from "./booklet-order";
import {
  OBJECTS_PER_TICK,
  ToolError,
  derivedName,
  loadPdf,
  pdfOut,
  savePdf,
  stem,
  withBatchZip,
  zipOutputs,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { aplanar, cambiarTamano, variasPorHoja } from "./layout";
import { imageDpi } from "./dpi";
import { exifOrientation, extractExif } from "./exif";
import type { ImageCodec } from "./imagetools";
import { toEmbeddable } from "./images";
import { checkImagePixels } from "./inputs";
import { sniffImage } from "./sniff";
import { parsePageRanges } from "./ranges";
import type { Encoder, PdfRenderer } from "./render";
import { notesFor, type Locale } from "./notes";
import { embedPhoto } from "./incrustar";

type Box = [number, number, number, number];

function visible(page: PDFPage): Box {
  const b = page.getCropBox();
  return [b.x, b.y, b.x + b.width, b.y + b.height];
}

function rotationOf(page: PDFPage): 0 | 90 | 180 | 270 {
  return (((page.getRotation().angle % 360) + 360) % 360) as 0 | 90 | 180 | 270;
}

/**
 * Mitades de la página tal como se ve, en el espacio de usuario: [primera, segunda] en orden de lectura
 * (izquierda y derecha en un corte vertical; arriba y abajo en uno horizontal).
 */
export function halves(box: Box, rotation: 0 | 90 | 180 | 270, cut: "vertical" | "horizontal"): [Box, Box] {
  const [x0, y0, x1, y1] = box;
  const xm = (x0 + x1) / 2;
  const ym = (y0 + y1) / 2;
  const left: Box = [x0, y0, xm, y1];
  const right: Box = [xm, y0, x1, y1];
  const bottom: Box = [x0, y0, x1, ym];
  const top: Box = [x0, ym, x1, y1];
  // Lo que se ve a la izquierda o arriba según el giro (90: arriba-izquierda = abajo-izquierda del usuario).
  const table: Record<number, Record<"vertical" | "horizontal", [Box, Box]>> = {
    0: { vertical: [left, right], horizontal: [top, bottom] },
    90: { vertical: [bottom, top], horizontal: [left, right] },
    180: { vertical: [right, left], horizontal: [bottom, top] },
    270: { vertical: [top, bottom], horizontal: [right, left] },
  };
  return table[rotation][cut];
}

export interface CortarMitadOptions {
  corte: "auto" | "vertical" | "horizontal";
  orden: "izq_der" | "der_izq";
  respetar_portadas: boolean;
  deshacer_folleto: boolean;
}

function setBoxes(page: PDFPage, [x0, y0, x1, y1]: Box): void {
  page.setMediaBox(x0, y0, x1 - x0, y1 - y0);
  page.setCropBox(x0, y0, x1 - x0, y1 - y0);
  for (const key of ["TrimBox", "BleedBox", "ArtBox"]) page.node.delete(PDFName.of(key));
}

export async function cortarMitad(files: InFile[], o: CortarMitadOptions, progress?: Progress): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  for (const [n, file] of files.entries()) {
    const src = await loadPdf(file);
    const out = await PDFDocument.create({ updateMetadata: false });
    const total = src.getPageCount();
    // Cada elemento: índice de página de origen y caja (null = página sin cortar).
    const parts: { index: number; box: Box | null }[] = [];
    for (let i = 0; i < total; i += 1) {
      const page = src.getPage(i);
      const keep = o.respetar_portadas && !o.deshacer_folleto && (i === 0 || i === total - 1);
      if (keep) {
        parts.push({ index: i, box: null });
        continue;
      }
      const rotation = rotationOf(page);
      const box = visible(page);
      const shownW = rotation % 180 ? box[3] - box[1] : box[2] - box[0];
      const shownH = rotation % 180 ? box[2] - box[0] : box[3] - box[1];
      const cut = o.corte === "auto" ? (shownW >= shownH ? "vertical" : "horizontal") : o.corte;
      let [first, second] = halves(box, rotation, cut);
      if (cut === "vertical" && o.orden === "der_izq") [first, second] = [second, first];
      parts.push({ index: i, box: first }, { index: i, box: second });
    }
    let order = parts;
    if (o.deshacer_folleto) {
      // Las mitades salen en orden de imposición; se devuelven al orden de lectura (A.4).
      // Cada hoja del folleto se escanea por sus dos caras: con un número impar de páginas falta (o sobra) una cara.
      if (parts.length % 4) throw new ToolError("INVALID_OPTIONS", `booklet_sides:${total}`);
      const logical = bookletOrder(parts.length);
      const reading: typeof parts = new Array(parts.length);
      logical.forEach(([left, right], side) => {
        reading[left] = parts[side * 2];
        reading[right] = parts[side * 2 + 1];
      });
      order = reading;
    }
    const copy = await addPages(
      out,
      src,
      order.map((p) => p.index),
    );
    // La numeración y las etiquetas de accesibilidad, no: de cada hoja salen dos páginas y cada una enseña su mitad.
    keepDocument(copy, { labels: false, structure: false, attachments: true });
    copy.pages.forEach((page, k) => {
      const box = order[k].box;
      if (box) setBoxes(page, box);
    });
    outputs.push(pdfOut(derivedName(file.name, "-mitades", "pdf"), await savePdf(out)));
    progress?.((n + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "mitades.zip"), notes: [] };
}

// ---------------------------------------------------------------- imprimir-pdf

export interface ImprimirOptions {
  paginas: "todas" | "rango" | "impares" | "pares";
  rango: string;
  orden_inverso: boolean;
  papel: "A4" | "Letter" | "A3" | "A5";
  escala: "ajustar" | "real";
  por_hoja: number;
  orden: "horizontal" | "vertical";
  bordes: boolean;
  gris: boolean;
  formularios_anotaciones: boolean;
  doble_cara: "no" | "manual";
  reversos_invertidos: boolean;
}

/** ¿Permite imprimir? Bit 3 de /P del diccionario /Encrypt (sin descifrar el archivo). */
export async function printAllowed(file: InFile): Promise<boolean> {
  // Un PDF que no se puede abrir no se decide aquí: loadPdf dice después qué le pasa (antes era «Algo ha fallado»).
  const doc = await PDFDocument.load(file.bytes, {
    ignoreEncryption: true,
    updateMetadata: false,
    parseSpeed: OBJECTS_PER_TICK,
  }).catch(() => null);
  if (!doc) return true;
  const encrypt = doc.context.trailerInfo.Encrypt;
  if (!encrypt) return true;
  const dict = doc.context.lookup(encrypt);
  const p = dict && "get" in dict ? (dict as { get(n: PDFName): unknown }).get(PDFName.of("P")) : undefined;
  if (!(p instanceof PDFNumber)) return true;
  return (p.asNumber() & 4) !== 0;
}

function selectPages(total: number, o: ImprimirOptions): number[] {
  let pages = Array.from({ length: total }, (_, i) => i);
  if (o.paginas === "impares") pages = pages.filter((i) => i % 2 === 0);
  else if (o.paginas === "pares") pages = pages.filter((i) => i % 2 === 1);
  else if (o.paginas === "rango") {
    try {
      pages = parsePageRanges(o.rango, total);
    } catch (err) {
      throw new ToolError("INVALID_OPTIONS", String((err as Error).message));
    }
  }
  if (!pages.length) throw new ToolError("INVALID_OPTIONS", "print_none");
  return o.orden_inverso ? pages.reverse() : pages;
}

async function grayRaster(bytes: Uint8Array, renderer: PdfRenderer, encoder: Encoder): Promise<Uint8Array> {
  const doc = await renderer.open(bytes);
  const out = await PDFDocument.create();
  try {
    for (let i = 0; i < doc.pageCount; i += 1) {
      const size = doc.pageSize(i);
      const img = await doc.render(i, 150 / 72);
      const d = img.data;
      for (let p = 0; p < d.length; p += 4) {
        const y = Math.round(0.299 * d[p] + 0.587 * d[p + 1] + 0.114 * d[p + 2]);
        d[p] = d[p + 1] = d[p + 2] = y;
      }
      const jpg = await out.embedJpg(await encoder(img, "jpg", 85));
      out.addPage([size.width, size.height]).drawImage(jpg, { x: 0, y: 0, width: size.width, height: size.height });
    }
  } finally {
    doc.close();
  }
  return savePdf(out);
}

export async function imprimir(
  files: InFile[],
  o: ImprimirOptions,
  env: { renderer?: PdfRenderer; encoder?: Encoder; locale?: Locale },
  progress?: Progress,
): Promise<ToolResult> {
  if (files.length !== 1) throw new ToolError("TOO_MANY_FILES", "Se imprime un PDF cada vez");
  const file = files[0];
  if (!(await printAllowed(file))) throw new ToolError("PRINT_RESTRICTED", file.name);
  const src = await loadPdf(file);
  // Formularios y anotaciones: aplanados para que salgan en papel, o quitados.
  let base: Uint8Array;
  if (o.formularios_anotaciones) {
    base = (await aplanar([{ name: file.name, bytes: await savePdf(src) }], { aplanar: "ambos" })).outputs[0].bytes;
  } else {
    for (const page of src.getPages()) page.node.delete(PDFName.of("Annots"));
    src.catalog.delete(PDFName.of("AcroForm"));
    base = await savePdf(src);
  }
  const flat = await PDFDocument.load(base, { parseSpeed: OBJECTS_PER_TICK });
  const picked = await PDFDocument.create();
  await addPages(picked, flat, selectPages(flat.getPageCount(), o));
  const tmp: InFile = { name: file.name, bytes: await savePdf(picked) };
  progress?.(0.3);
  const sheets =
    o.por_hoja > 1
      ? await variasPorHoja([tmp], {
          por_hoja: o.por_hoja,
          orden: o.orden,
          hoja: o.papel,
          orientacion: "auto",
          margenes: 0,
          direccion: "ltr",
          bordes: o.bordes,
          color_borde: "#000000",
          ancho_borde: 0.5,
        })
      : await cambiarTamano([tmp], {
          tamano: o.papel,
          ancho: 0,
          alto: 0,
          unidad: "mm",
          orientacion: "auto",
          paginas: "todas",
          contenido: o.escala === "ajustar" ? "escalar" : "centrar",
        });
  let bytes = sheets.outputs[0].bytes;
  progress?.(0.6);
  if (o.gris) {
    if (!env.renderer || !env.encoder) throw new ToolError("INTERNAL", "Falta el renderizador");
    bytes = await grayRaster(bytes, env.renderer, env.encoder);
  }
  const name = `${stem(file.name)}-impresion.pdf`;
  if (o.doble_cara !== "manual")
    return { outputs: [pdfOut(name, bytes)], notes: [notesFor(env.locale).printActualSize] };
  const all = await PDFDocument.load(bytes, { parseSpeed: OBJECTS_PER_TICK });
  const fronts = await PDFDocument.create();
  const backs = await PDFDocument.create();
  const count = all.getPageCount();
  const frontIdx = Array.from({ length: count }, (_, i) => i).filter((i) => i % 2 === 0);
  let backIdx = Array.from({ length: count }, (_, i) => i).filter((i) => i % 2 === 1);
  if (o.reversos_invertidos) backIdx = backIdx.reverse();
  await addPages(fronts, all, frontIdx);
  // Con un número impar de hojas y el montón invertido, el primer reverso corresponde a la última hoja: va en blanco.
  if (count % 2 && o.reversos_invertidos) backs.addPage([all.getPage(0).getWidth(), all.getPage(0).getHeight()]);
  await addPages(backs, all, backIdx);
  const parts = [
    pdfOut(`${stem(file.name)}-anversos.pdf`, await savePdf(fronts)),
    pdfOut(`${stem(file.name)}-reversos.pdf`, await savePdf(backs)),
  ];
  return {
    outputs: [...parts, zipOutputs(parts, `${stem(file.name)}-doble-cara.zip`)],
    notes: [notesFor(env.locale).printManualDuplex],
  };
}

// ---------------------------------------------------------------- montar-pdf

export interface MontarPage {
  /** Índice del archivo de entrada. */
  file: number;
  /** Página del PDF (desde 0); se ignora en las imágenes. */
  page: number;
  /** Giro añadido. */
  rotate: 0 | 90 | 180 | 270;
}

export interface MontarOptions {
  docs: { name: string; pages: MontarPage[] }[];
}

const A4_PT = [595.28, 841.89];

/**
 * Lo que mide la página de una imagen: lo que diga la propia imagen (un escáner lo dice bien) o, si no lo dice, 96 ppp sin pasar
 * de la hoja del documento. A 96 ppp, una foto de móvil era una página de más de un metro entre hojas A4.
 */
function photoSize(bytes: Uint8Array, image: { width: number; height: number }, sheet: number[]): [number, number] {
  const own = imageDpi(bytes);
  if (own) {
    const turned = exifOrientation(extractExif(bytes)) > 4;
    const [x, y] = turned ? [own[1], own[0]] : own;
    return [(image.width / x) * 72, (image.height / y) * 72];
  }
  const [w, h] = [image.width * 0.75, image.height * 0.75];
  const [short, long] = [Math.min(...sheet), Math.max(...sheet)];
  const scale = Math.min(1, long / Math.max(w, h), short / Math.min(w, h));
  return [w * scale, h * scale];
}

export async function montar(
  files: InFile[],
  o: MontarOptions,
  toPng?: (f: InFile) => Promise<Uint8Array>,
  progress?: Progress,
  locale?: Locale,
  codec?: ImageCodec,
): Promise<ToolResult> {
  const docs = (o.docs ?? []).filter((d) => d.pages.length);
  if (!docs.length) throw new ToolError("INVALID_OPTIONS", "No hay ningún documento con páginas");
  const sources = new Map<number, PDFDocument>();
  const outputs: OutFile[] = [];
  const extOf = (file: InFile) => {
    const named = file.name.split(".").pop()?.toLowerCase() ?? "";
    // Las imágenes, por su contenido: un PNG llamado .jpg fallaba como «archivo dañado».
    return named === "pdf" ? named : (sniffImage(file.bytes) ?? named);
  };
  for (const [n, d] of docs.entries()) {
    const out = await PDFDocument.create({ updateMetadata: false });
    // Las páginas de cada PDF se copian de una vez: de una en una, cada página traía otra vez las letras y las imágenes
    // comunes, y los enlaces entre ellas se perdían.
    const wanted = new Map<number, number[]>();
    for (const ref of d.pages) {
      const file = files[ref.file];
      if (!file) throw new ToolError("INVALID_OPTIONS", "Página de un archivo que no existe");
      if (extOf(file) !== "pdf") continue;
      if (!sources.has(ref.file)) sources.set(ref.file, await loadPdf(file));
      if (ref.page < 0 || ref.page >= sources.get(ref.file)!.getPageCount())
        throw new ToolError("INVALID_OPTIONS", "Página fuera de rango");
      wanted.set(ref.file, [...(wanted.get(ref.file) ?? []), ref.page]);
    }
    const copies = new Map<number, PageCopy>();
    for (const [index, pages] of wanted) copies.set(index, await copyPages(out, sources.get(index)!, pages));
    const photos = new Map<PDFPage, OwnElement[]>();
    // La página más grande de las que ya había: una foto no la pasa.
    const sheet = [...copies.values()]
      .flatMap((copy) => copy.pages.map((p) => p.getSize()))
      .reduce((most, { width, height }) => (width * height > most[0] * most[1] ? [width, height] : most), [0, 0]);
    const pending = new Map([...copies].map(([index, copy]) => [index, copy.pages.values()]));
    for (const ref of d.pages) {
      const file = files[ref.file];
      const ext = extOf(file);
      let page: PDFPage;
      if (ext === "pdf") {
        page = out.addPage(pending.get(ref.file)!.next().value!);
      } else {
        const asIs = ext === "jpg" || ext === "jpeg" || ext === "png";
        if (!asIs && !toPng) throw new ToolError("UNSUPPORTED_FORMAT", file.name);
        const bytes = asIs ? file.bytes : await toEmbeddable(file, toPng!, codec);
        // Los PNG se descomprimen enteros: una imagen enorme se rechaza antes (las demás ya pasan por toPng).
        if (ext === "png") checkImagePixels(file);
        const image = await embedPhoto(out, bytes).catch(() => {
          throw new ToolError("CORRUPT_FILE", `file_damaged:${file.name}`);
        });
        const [w, h] = photoSize(file.bytes, image, wanted.size ? sheet : A4_PT);
        page = out.addPage([w, h]);
        marked(page, "Figure", 0, () => page.drawImage(image, { x: 0, y: 0, width: w, height: h }));
        photos.set(page, [{ role: "Figure", mcid: 0 }]);
      }
      if (ref.rotate) page.setRotation(degrees((rotationOf(page) + ref.rotate) % 360));
    }
    const joined = [...copies.values()];
    if (joined.length === 1 && joined[0].pages.length === d.pages.length) keepDocument(joined[0]);
    else {
      writeOutline(out, joined.flatMap(copyOutline));
      if (joined.length) keepSharedLanguage(joined);
      keepStructure(out, joined, photos);
    }
    const name = `${(d.name || `documento-${n + 1}`).replace(/[\\/:*?"<>|]+/g, "-").replace(/\.pdf$/i, "")}.pdf`;
    outputs.push(pdfOut(name, await savePdf(out)));
    progress?.((n + 1) / docs.length);
  }
  const notes = [...sources].flatMap(([index, src]) => {
    const count = attachmentCount(src);
    return count ? [notesFor(locale).attachmentsNotCopied(files[index].name, count)] : [];
  });
  return { outputs: withBatchZip(outputs, "documentos.zip"), notes };
}
