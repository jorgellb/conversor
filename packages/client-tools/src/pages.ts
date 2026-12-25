// girar-pdf, eliminar-paginas-pdf, extraer-paginas-pdf, organizar-pdf y dividir-pdf (A.4).
import { PDFDocument, degrees, type PDFRef } from "@cantoo/pdf-lib";

import {
  ToolError,
  derivedName,
  loadPdf,
  pdfOut,
  savePdf,
  stem,
  withBatchZip,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { addPages, annotsByPage } from "./copypages";
import { attachmentCount, keepDocument } from "./documento";
import { isBlankPage, readTopLevelOutline } from "./pdfutil";
import { parsePageOrder, parsePageRanges } from "./ranges";
import { notesFor, type Locale } from "./notes";

export interface GirarOptions {
  angulo: 90 | -90 | 180;
  paginas: string;
  por_pagina: Record<string, number>;
}

export interface EliminarOptions {
  paginas: string;
}

export interface ExtraerOptions {
  paginas: string;
  salida: "un_pdf" | "un_pdf_por_pagina";
}

export interface OrganizarOptions {
  /** Páginas desde 1; también como texto con rangos («1-3, 5, 9-7»), como lo escribe el formulario. */
  orden: number[] | string;
  invertir: boolean;
  intercalar: boolean;
}

export interface DividirOptions {
  modo: "cada_n" | "pares_impares" | "mitades" | "personalizado" | "marcadores" | "tamano" | "en_blanco";
  n: number;
  dividir_despues: string;
  tamano_mb: number;
  patron_nombre: string;
}

/** El mismo documento con otras páginas. `whole`: sigue siendo él, y no un trozo, así que conserva también sus adjuntos. */
async function subset(
  src: PDFDocument,
  indices: number[],
  { whole = false, annots }: { whole?: boolean; annots?: PDFRef[][] } = {},
): Promise<PDFDocument> {
  const out = await PDFDocument.create({ updateMetadata: false });
  keepDocument(await addPages(out, src, indices, annots), { attachments: whole });
  return out;
}

/** Los adjuntos no pasan a los trozos: se dice, para que nadie los eche en falta ni los envíe sin saberlo. */
function attachmentNotes(doc: PDFDocument, file: InFile, locale?: Locale): string[] {
  const count = attachmentCount(doc);
  return count ? [notesFor(locale).attachmentsNotCopied(file.name, count)] : [];
}

export async function girar(files: InFile[], o: GirarOptions, progress?: Progress): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  for (const [n, file] of files.entries()) {
    const doc = await loadPdf(file);
    const pages = doc.getPages();
    const selected = new Set(parsePageRanges(o.paginas, pages.length));
    pages.forEach((page, i) => {
      const extra = o.por_pagina?.[String(i + 1)];
      const delta = extra !== undefined ? extra : selected.has(i) ? o.angulo : 0;
      if (delta % 90 !== 0) throw new ToolError("INVALID_OPTIONS", "rotate_90");
      if (delta) page.setRotation(degrees((((page.getRotation().angle + delta) % 360) + 360) % 360));
    });
    outputs.push(pdfOut(derivedName(file.name, "", "pdf"), await savePdf(doc)));
    progress?.((n + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "pdf-girados.zip"), notes: [] };
}

export async function eliminar(files: InFile[], o: EliminarOptions): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  for (const file of files) {
    const doc = await loadPdf(file);
    const total = doc.getPageCount();
    const remove = new Set(parsePageRanges(o.paginas, total));
    const keep = Array.from({ length: total }, (_, i) => i).filter((i) => !remove.has(i));
    if (!keep.length) throw new ToolError("INVALID_OPTIONS", "delete_all");
    outputs.push(pdfOut(derivedName(file.name, "", "pdf"), await savePdf(await subset(doc, keep, { whole: true }))));
  }
  return { outputs: withBatchZip(outputs, "pdf-sin-paginas.zip"), notes: [] };
}

export async function extraer(files: InFile[], o: ExtraerOptions, locale?: Locale): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  for (const file of files) {
    const doc = await loadPdf(file);
    notes.push(...attachmentNotes(doc, file, locale));
    const indices = parsePageRanges(o.paginas, doc.getPageCount());
    if (o.salida === "un_pdf_por_pagina") {
      const annots = annotsByPage(doc);
      for (const i of indices) {
        outputs.push(pdfOut(`${stem(file.name)}-${i + 1}.pdf`, await savePdf(await subset(doc, [i], { annots }))));
      }
    } else {
      outputs.push(pdfOut(derivedName(file.name, "-extracto", "pdf"), await savePdf(await subset(doc, indices))));
    }
  }
  return { outputs: withBatchZip(outputs, "paginas-extraidas.zip"), notes };
}

/** Orden final de las páginas (índices desde 0). Exportada para la vista de miniaturas. */
export function organizedOrder(total: number, o: OrganizarOptions): number[] {
  let order: number[];
  const pages = typeof o.orden === "string" ? parsePageOrder(o.orden, total) : (o.orden ?? []);
  if (pages.length) {
    order = pages.map((p) => {
      if (!Number.isInteger(p) || p < 1 || p > total)
        throw new ToolError("INVALID_OPTIONS", `page_missing:${p}>${total}`);
      return p - 1;
    });
  } else {
    order = Array.from({ length: total }, (_, i) => i);
  }
  if (o.intercalar) {
    // Escaneo a doble cara en dos pasadas: primero los anversos y después los reversos en orden inverso.
    const fronts = order.slice(0, Math.ceil(order.length / 2));
    const backs = order.slice(Math.ceil(order.length / 2)).reverse();
    order = fronts.flatMap((f, i) => (i < backs.length ? [f, backs[i]] : [f]));
  }
  if (o.invertir) order = [...order].reverse();
  return order;
}

export async function organizar(files: InFile[], o: OrganizarOptions): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  for (const file of files) {
    const doc = await loadPdf(file);
    const order = organizedOrder(doc.getPageCount(), o);
    outputs.push(pdfOut(derivedName(file.name, "", "pdf"), await savePdf(await subset(doc, order, { whole: true }))));
  }
  return { outputs: withBatchZip(outputs, "pdf-ordenados.zip"), notes: [] };
}

/**
 * Nombre de cada parte de dividir-pdf. El patrón admite los marcadores en español y en inglés, que es lo que enseña la
 * página en inglés: `{nombre}`/`{name}`, `{desde}`/`{from}`, `{hasta}`/`{to}`, y `{n}` en los dos. Se sustituyen de una
 * pasada, así que un nombre de archivo con llaves no se vuelve a interpretar.
 */
export function partName(pattern: string, file: InFile, n: number, from: number, to: number): string {
  const fields: Record<string, string> = {
    nombre: stem(file.name),
    name: stem(file.name),
    n: String(n),
    desde: String(from + 1),
    from: String(from + 1),
    hasta: String(to + 1),
    to: String(to + 1),
  };
  const base = (pattern || "{nombre}-{n}")
    .replace(/\{(\w+)\}/g, (match, key: string) => (Object.hasOwn(fields, key) ? fields[key] : match))
    .replace(/[^\p{L}\p{N}._ -]+/gu, "-")
    .slice(0, 120);
  return `${base || stem(file.name)}.pdf`;
}

/** Trozos de tantas páginas seguidas como quepan en `limitBytes`. */
async function groupsBySize(doc: PDFDocument, limitBytes: number, annots: PDFRef[][]): Promise<number[][]> {
  const groups: number[][] = [];
  const total = doc.getPageCount();
  for (let start = 0; start < total;) {
    const from = start;
    const group = (count: number) => Array.from({ length: count }, (_, i) => from + i);
    // De una en una habría que guardar el trozo entero por cada página: se prueba con las que caben a ojo según lo que han
    // pesado las últimas y, si eso no estrecha la búsqueda, por la mitad.
    let fits = 1;
    let tooMany = total - from + 1;
    let guess = groups.at(-1)?.length ?? total;
    while (tooMany - fits > 1) {
      const count = guess > fits && guess < tooMany ? guess : (fits + tooMany) >> 1;
      const size = (await savePdf(await subset(doc, group(count), { annots }))).length;
      if (size > limitBytes) tooMany = count;
      else fits = count;
      const next = Math.floor((count * limitBytes) / size);
      guess = next === guess ? 0 : next;
    }
    groups.push(group(fits));
    start += fits;
  }
  return groups;
}

export async function dividir(
  files: InFile[],
  o: DividirOptions,
  progress?: Progress,
  locale?: Locale,
): Promise<ToolResult> {
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  for (const [fileIndex, file] of files.entries()) {
    const doc = await loadPdf(file);
    notes.push(...attachmentNotes(doc, file, locale));
    const total = doc.getPageCount();
    const annots = annotsByPage(doc);
    const all = Array.from({ length: total }, (_, i) => i);
    let groups: number[][] = [];
    switch (o.modo) {
      case "cada_n": {
        const n = Math.max(1, Math.floor(o.n || 1));
        for (let i = 0; i < total; i += n) groups.push(all.slice(i, i + n));
        break;
      }
      case "pares_impares":
        groups = [all.filter((i) => i % 2 === 0), all.filter((i) => i % 2 === 1)].filter((g) => g.length);
        break;
      case "mitades": {
        const half = Math.ceil(total / 2);
        groups = [all.slice(0, half), all.slice(half)].filter((g) => g.length);
        break;
      }
      case "personalizado": {
        const cuts = [...new Set(parsePageRanges(o.dividir_despues, total))].sort((a, b) => a - b);
        let start = 0;
        for (const cut of cuts) {
          if (cut + 1 > start && cut + 1 < total) {
            groups.push(all.slice(start, cut + 1));
            start = cut + 1;
          }
        }
        groups.push(all.slice(start));
        break;
      }
      case "marcadores": {
        const starts = [...new Set(readTopLevelOutline(doc).map((m) => m.pageIndex))].sort((a, b) => a - b);
        if (!starts.length) throw new ToolError("INVALID_OPTIONS", "split_no_bookmarks");
        if (starts[0] !== 0) starts.unshift(0);
        groups = starts.map((s, i) => all.slice(s, i + 1 < starts.length ? starts[i + 1] : total));
        break;
      }
      case "tamano":
        groups = await groupsBySize(doc, o.tamano_mb * 1024 * 1024, annots);
        for (const group of groups) {
          if (group.length > 1) continue;
          if ((await savePdf(await subset(doc, group, { annots }))).length > o.tamano_mb * 1024 * 1024) {
            notes.push(notesFor(locale).pageOverSize);
            break;
          }
        }
        break;
      case "en_blanco": {
        let current: number[] = [];
        for (const i of all) {
          if (isBlankPage(doc.getPage(i))) {
            if (current.length) groups.push(current);
            current = [];
          } else {
            current.push(i);
          }
        }
        if (current.length) groups.push(current);
        if (!groups.length) throw new ToolError("INVALID_OPTIONS", "split_all_blank");
        break;
      }
      default:
        throw new ToolError("INVALID_OPTIONS", `Modo no válido: ${String(o.modo)}`);
    }
    for (const [n, group] of groups.entries()) {
      outputs.push(
        pdfOut(
          partName(o.patron_nombre, file, n + 1, group[0], group[group.length - 1]),
          await savePdf(await subset(doc, group, { annots })),
        ),
      );
      progress?.((fileIndex + (n + 1) / groups.length) / files.length);
    }
    progress?.((fileIndex + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "pdf-divididos.zip"), notes };
}
