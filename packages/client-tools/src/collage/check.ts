// Comprobación del documento del collage (12.3). Sin pdf-lib: la tarjeta la usa también en la página, en el hilo principal.
import type { InFile } from "../common";
import { ToolError } from "../tool-error";
import { LIMITS, type CellShape, type CollageDoc, type PhotoFilter } from "./model";
import { QR_MAX, QR_MAX_BYTES, qrBytes } from "./qr";

const ALIGNS = ["start", "middle", "end"];
const FONT_KINDS = ["sans", "serif", "mono"];

const CELL_SHAPES: CellShape[] = ["rect", "ellipse", "corazon", "estrella", "arco"];
const FILTERS: PhotoFilter[] = ["ninguno", "byn", "sepia", "calido", "frio", "vintage", "vivo"];

export const finite = (v: unknown) => typeof v === "number" && Number.isFinite(v);

/** Comprueba el documento que llega de la página (12.3): límites, números válidos y referencias a fotos que existen. */
export function validateDoc(doc: CollageDoc, files: Map<string, InFile>): void {
  const bad = (why: string) => {
    throw new ToolError("INVALID_OPTIONS", why);
  };
  if (!doc || doc.version !== 1 || !Array.isArray(doc.pages)) bad("Documento no válido");
  if (files.size > LIMITS.photos) bad("Demasiadas fotos");
  const { width, height } = doc.paper ?? {};
  if (!finite(width) || !finite(height) || width < 20 || height < 20 || width > 1200 || height > 1200)
    bad("Papel no válido");
  if (!doc.pages.length || doc.pages.length > LIMITS.pages) bad("Número de páginas no válido");
  for (const v of [doc.margin, doc.gap, doc.radius]) if (!finite(v) || v < 0 || v > 100) bad("Medidas no válidas");
  for (const page of doc.pages) {
    if (!Array.isArray(page.cells) || !Array.isArray(page.items)) bad("Página no válida");
    if (page.cells.length > LIMITS.cellsPerPage || page.items.length > LIMITS.itemsPerPage) bad("Demasiados elementos");
    for (const c of [...page.cells, ...page.items]) {
      if (
        ![c.x, c.y, c.w, c.h, c.rotation].every(finite) ||
        c.w <= 0 ||
        c.h <= 0 ||
        c.w > 3 * width ||
        c.h > 3 * height
      )
        bad("Medidas no válidas");
    }
    for (const c of page.cells) {
      if (c.photo !== null && !files.has(c.photo)) bad(`Falta la foto ${c.photo}`);
      if (![c.zoom, c.panX, c.panY].every(finite)) bad("Encuadre no válido");
      for (const v of [c.radius, c.captionHeight])
        if (v !== undefined && (!finite(v) || v < 0 || v > 100)) bad("Medidas no válidas");
      if (c.caption !== undefined && (typeof c.caption !== "string" || c.caption.length > LIMITS.captionLength))
        bad("Pie de foto no válido");
    }
    for (const it of page.items) {
      if (it.kind === "text" && (typeof it.text !== "string" || it.text.length > LIMITS.textLength))
        bad("Texto no válido");
      if (it.kind === "text" && ![it.curve ?? 0, it.outlineWidth ?? 0].every(finite)) bad("Texto no válido");
      if (
        it.kind === "text" &&
        (!finite(it.size) ||
          it.size < 0.5 ||
          it.size > 200 ||
          !ALIGNS.includes(it.align) ||
          !FONT_KINDS.includes(it.font))
      )
        bad("Texto no válido");
      if (it.kind === "shape" && (!finite(it.strokeWidth) || it.strokeWidth < 0 || it.strokeWidth > 20))
        bad("Forma no válida");
      if (
        it.kind === "qr" &&
        (typeof it.data !== "string" || it.data.length > QR_MAX || qrBytes(it.data) > QR_MAX_BYTES)
      )
        bad("Código QR no válido");
      if (!["text", "sticker", "shape", "qr"].includes(it.kind)) bad("Elemento no válido");
    }
    for (const c of page.cells) {
      if (!CELL_SHAPES.includes(c.shape)) bad("Forma no válida");
      if (c.filter !== undefined && !FILTERS.includes(c.filter)) bad("Filtro no válido");
    }
    if (page.background !== undefined) {
      const b = page.background;
      if (typeof b !== "object" || b === null || !["color", "degradado", "imagen", "patron"].includes(b.kind))
        bad("Fondo no válido");
      if (b.kind === "imagen" && b.image && !files.has(b.image)) bad("Falta la foto del fondo");
    }
    if (
      page.realSize !== undefined &&
      (typeof page.realSize !== "object" || page.realSize === null || typeof page.realSize.cutMarks !== "boolean")
    )
      bad("Página no válida");
    if (page.documentation !== undefined && typeof page.documentation !== "boolean") bad("Página no válida");
  }
  if (doc.background?.kind === "imagen" && doc.background.image && !files.has(doc.background.image))
    bad("Falta la foto del fondo");
  const short = (v: unknown, max: number) =>
    v === undefined || v === null || (typeof v === "string" && v.length <= max);
  if (!short(doc.header, LIMITS.headerLength) || !short(doc.pageNumbers, 60)) bad("Encabezado no válido");
  if (doc.captions !== undefined && (typeof doc.captions !== "object" || doc.captions === null))
    bad("Pies de foto no válidos");
  if (doc.photoDates !== undefined) {
    if (typeof doc.photoDates !== "object" || doc.photoDates === null) bad("Fechas no válidas");
    for (const v of Object.values(doc.photoDates)) if (!short(v, 40)) bad("Fechas no válidas");
  }
}
