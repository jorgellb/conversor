// Comprobación de la tarjeta y reparto en la hoja. Sin pdf-lib: los usa también la página, en el hilo principal.
import type { InFile } from "../common";
import { finite, validateDoc } from "../collage/check";
import { ToolError } from "../tool-error";
import { CARD_LIMITS, FACES, type CardDoc } from "./model";

const SHEETS = { A4: [210, 297], Letter: [215.9, 279.4] } as const;
// Lo que no imprimen la mayoría de las impresoras de casa; las marcas de corte caben en la separación entre tarjetas.
export const SHEET_MARGIN = 6;
export const GAP = 8;

export function validateCard(doc: CardDoc, files: Map<string, InFile>): void {
  const bad = (why: string) => {
    throw new ToolError("INVALID_OPTIONS", why);
  };
  if (!doc || doc.version !== 1 || !Object.hasOwn(FACES, doc.format) || !doc.collage) bad("Tarjeta no válida");
  const { width, height } = doc.size ?? {};
  if (!finite(width) || !finite(height) || width < 50 || height < 50 || width > 320 || height > 320)
    bad("Tamaño no válido");
  const c = doc.collage;
  if (!c.paper || Math.abs(c.paper.width - width) > 0.01 || Math.abs(c.paper.height - height) > 0.01)
    bad("Tamaño no válido");
  if (!Array.isArray(c.pages) || c.pages.length !== FACES[doc.format].length) bad("Caras no válidas");
  validateDoc(c, files);
  const r = doc.recipients;
  if (r !== undefined) {
    if (
      !Array.isArray(r.headers) ||
      !Array.isArray(r.rows) ||
      r.headers.length > CARD_LIMITS.headers ||
      r.rows.length > CARD_LIMITS.recipients
    )
      bad("Destinatarios no válidos");
    for (const v of [...r.headers, ...r.rows.flat()])
      if (typeof v !== "string" || v.length > CARD_LIMITS.cell) bad("Destinatarios no válidos");
  }
}

/** Cuántas piezas caben por hoja y en qué orientación de la hoja (la que más admite). */
export function sheetGrid(piece: { width: number; height: number }, papel: "A4" | "Letter") {
  let best = { cols: 0, rows: 0, width: 0, height: 0 };
  for (const [sw, sh] of [SHEETS[papel], [SHEETS[papel][1], SHEETS[papel][0]]] as const) {
    const cols = Math.floor((sw - 2 * SHEET_MARGIN + GAP) / (piece.width + GAP));
    const rows = Math.floor((sh - 2 * SHEET_MARGIN + GAP) / (piece.height + GAP));
    if (cols * rows > best.cols * best.rows) best = { cols, rows, width: sw, height: sh };
  }
  return best;
}
