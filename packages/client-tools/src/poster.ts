// poster-en-varias-hojas (D-461): una página o una foto grande repartida en hojas que se imprimen y se pegan.
import {
  PDFDocument,
  PrintScaling,
  StandardFonts,
  clip,
  endPath,
  popGraphicsState,
  pushGraphicsState,
  rectangle,
  rgb,
  type PDFFont,
  type PDFImage,
  type PDFEmbeddedPage,
  type PDFPage,
} from "@cantoo/pdf-lib";

import {
  MM_TO_PT,
  ToolError,
  derivedName,
  extOf,
  loadPdf,
  pdfOut,
  savePdf,
  withBatchZip,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { embedPages } from "./copypages";
import { embedPhoto } from "./incrustar";
import { checkImagePixels } from "./inputs";
import { drawUpright, orient, paper, rotationOf, shown, type Rotation } from "./layout";
import { notesFor, type Locale } from "./notes";
import { parsePageRanges } from "./ranges";

export interface PosterOptions {
  medida: "hojas" | "ancho" | "real";
  hojas: number;
  ancho_cm: number;
  hoja: string;
  orientacion: "auto" | "vertical" | "horizontal";
  /** Lo que se repite entre una hoja y la siguiente, para pegarlas, en milímetros. */
  solape: number;
  /** Borde de cada hoja que la impresora no llega a imprimir, en milímetros. */
  margen: number;
  marcas: boolean;
  paginas: string;
}

/** Más hojas por póster que estas es, casi siempre, una medida mal puesta. */
const MOST_SHEETS = 300;
/** Una foto no dice cuánto mide: a tamaño real, 96 píxeles por pulgada, como en la pantalla. */
const PX_TO_PT = 0.75;
/** Con menos borde no caben las marcas ni el número de la hoja. */
const LEAST_FOR_MARKS = 4 * MM_TO_PT;

export interface PosterPlan {
  sheet: [number, number];
  cols: number;
  rows: number;
  /** El póster entero, en puntos. */
  width: number;
  height: number;
  /** Lo que se imprime en cada hoja. */
  inner: [number, number];
}

export function planPoster(page: { width: number; height: number }, o: PosterOptions): PosterPlan {
  const [margin, lap] = [o.margen * MM_TO_PT, o.solape * MM_TO_PT];
  let best: (PosterPlan & { score: number }) | null = null;
  for (const landscape of o.orientacion === "auto" ? [false, true] : [o.orientacion === "horizontal"]) {
    const sheet = orient(paper(o.hoja), landscape);
    const inner: [number, number] = [sheet[0] - 2 * margin, sheet[1] - 2 * margin];
    if (Math.min(...inner) - lap < 10 * MM_TO_PT) continue;
    const width =
      o.medida === "hojas"
        ? o.hojas * inner[0] - (o.hojas - 1) * lap
        : o.medida === "ancho"
          ? o.ancho_cm * 10 * MM_TO_PT
          : page.width;
    const height = (width * page.height) / page.width;
    // Una décima de milímetro de más no gasta otra hoja.
    const count = (total: number, side: number) => Math.max(1, Math.ceil((total - lap - 0.3) / (side - lap)));
    const [cols, rows] = [count(width, inner[0]), count(height, inner[1])];
    const filled = (width * height) / (cols * rows * inner[0] * inner[1]);
    // Con el ancho en hojas, la orientación cambia el tamaño del póster: manda la de la página (una Carta en A4 sale en 2 × 2
    // y no en 2 × 4 tumbadas) salvo que tire mucho más papel. Con la medida ya fijada, gana la de menos hojas.
    const natural = landscape === page.width > page.height ? 0.2 : 0;
    const score = filled + natural - (o.medida === "hojas" ? 0 : cols * rows * 10);
    if (!best || score > best.score + 1e-9) best = { sheet, cols, rows, width, height, inner, score };
  }
  if (!best) throw new ToolError("INVALID_OPTIONS", "poster_room");
  if (best.cols * best.rows > MOST_SHEETS)
    throw new ToolError("LIMIT_EXCEEDED", `poster_sheets:${best.cols * best.rows}>${MOST_SHEETS}`);
  const { score: _, ...plan } = best;
  return plan;
}

type Draw = (sheet: PDFPage, x: number, y: number, width: number, height: number) => void;

export async function poster(
  files: InFile[],
  o: PosterOptions,
  progress?: Progress,
  locale: Locale = "es",
): Promise<ToolResult> {
  const t = notesFor(locale);
  const outputs: OutFile[] = [];
  const notes = new Set<string>();
  for (const [n, file] of files.entries()) {
    const out = await PDFDocument.create({ updateMetadata: false });
    const font = await out.embedFont(StandardFonts.Helvetica);
    const parts: { size: { width: number; height: number }; draw: Draw; name: string }[] = [];
    if (extOf(file.name) === "pdf") {
      const src = await loadPdf(file);
      const pages = src.getPages();
      const embedded = (await embedPages(out, src)).pages;
      for (const i of parsePageRanges(o.paginas, pages.length))
        parts.push({
          size: shown(pages[i]),
          draw: upright(embedded[i], rotationOf(pages[i])),
          name: pages.length > 1 ? `${t.posterPage(i + 1)} · ` : "",
        });
    } else {
      checkImagePixels(file);
      const image = await embedPhoto(out, file.bytes);
      parts.push({
        size: { width: image.width * PX_TO_PT, height: image.height * PX_TO_PT },
        draw: picture(image),
        name: "",
      });
    }
    let sheets = 0;
    for (const part of parts) {
      const plan = planPoster(part.size, o);
      sheets += plan.cols * plan.rows;
      if (sheets > MOST_SHEETS * 4) throw new ToolError("LIMIT_EXCEEDED", `poster_sheets:${sheets}>${MOST_SHEETS * 4}`);
      if (part === parts[0])
        notes.add(t.posterSize(plan.width / MM_TO_PT / 10, plan.height / MM_TO_PT / 10, plan.cols, plan.rows));
      tile(out, plan, o, part.draw, font, (row, col) => part.name + t.posterSheet(row, col));
    }
    out.catalog.getOrCreateViewerPreferences().setPrintScaling(PrintScaling.None);
    outputs.push(pdfOut(derivedName(file.name, "-poster", "pdf"), await savePdf(out)));
    progress?.((n + 1) / files.length);
  }
  notes.add(t.printActualSize);
  return { outputs: withBatchZip(outputs, "posters.zip"), notes: [...notes] };
}

const upright =
  (page: PDFEmbeddedPage, rotation: Rotation): Draw =>
  (sheet, x, y, width, height) =>
    void drawUpright(sheet, page, rotation, x, y, width, height);
const picture =
  (image: PDFImage): Draw =>
  (sheet, x, y, width, height) =>
    sheet.drawImage(image, { x, y, width, height });

function tile(
  out: PDFDocument,
  plan: PosterPlan,
  o: PosterOptions,
  draw: Draw,
  font: PDFFont,
  label: (row: number, col: number) => string,
): void {
  const [margin, lap] = [o.margen * MM_TO_PT, o.solape * MM_TO_PT];
  const [w, h] = plan.inner;
  const [SW, SH] = plan.sheet;
  // Lo que sobra se reparte a los dos lados: el póster queda centrado en el conjunto de hojas.
  const spareX = (plan.cols * w - (plan.cols - 1) * lap - plan.width) / 2;
  const spareY = (plan.rows * h - (plan.rows - 1) * lap - plan.height) / 2;
  for (let row = 0; row < plan.rows; row += 1)
    for (let col = 0; col < plan.cols; col += 1) {
      const sheet = out.addPage([SW, SH]);
      sheet.pushOperators(pushGraphicsState(), rectangle(margin, margin, w, h), clip(), endPath());
      const left = margin + spareX - col * (w - lap);
      const top = SH - margin - spareY + row * (h - lap);
      draw(sheet, left, top - plan.height, plan.width, plan.height);
      sheet.pushOperators(popGraphicsState());
      if (!o.marcas || margin < LEAST_FOR_MARKS) continue;
      const long = Math.min(margin - 1.5 * MM_TO_PT, 6 * MM_TO_PT);
      const gray = rgb(0.45, 0.45, 0.45);
      const line = (x1: number, y1: number, x2: number, y2: number) =>
        sheet.drawLine({ start: { x: x1, y: y1 }, end: { x: x2, y: y2 }, thickness: 0.5, color: gray });
      // Fuera de la imagen: por dónde se corta (los bordes de lo impreso) y hasta dónde llega la hoja que se pega encima.
      const xs = [margin, SW - margin, ...(lap && col < plan.cols - 1 ? [SW - margin - lap] : [])];
      const ys = [margin, SH - margin, ...(lap && row < plan.rows - 1 ? [margin + lap] : [])];
      for (const x of xs) {
        line(x, margin - long, x, margin - 1);
        line(x, SH - margin + 1, x, SH - margin + long);
      }
      for (const y of ys) {
        line(margin - long, y, margin - 1, y);
        line(SW - margin + 1, y, SW - margin + long, y);
      }
      const text = label(row + 1, col + 1);
      const size = 7;
      sheet.drawText(text, {
        x: (SW - font.widthOfTextAtSize(text, size)) / 2,
        y: Math.max(2, margin - 1.5 * MM_TO_PT - size),
        size,
        font,
        color: gray,
      });
    }
}
