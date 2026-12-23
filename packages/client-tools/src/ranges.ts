// Rangos de páginas (A.0), con la misma semántica que core/options.py en el servidor.
import { ToolError } from "./tool-error";

// El segundo número, solo tras el guion: «2 4» se quedaba con la página 2 sin avisar de que sobraba el 4.
const RANGE_RE = /^\s*(?:(\d{1,9})\s*)?(?:(-)\s*(?:(\d{1,9})\s*)?)?$/;

/** «1-3, 5, 8-», «impares», «pares» o «todas» → índices desde 0, sin repetir y en el orden escrito. */
export function parsePageRanges(spec: string | null | undefined, total: number): number[] {
  if (total <= 0) return [];
  const s = (spec ?? "").trim().toLowerCase();
  if (!s || s === "todas" || s === "all") return Array.from({ length: total }, (_, i) => i);
  if (s === "impares" || s === "odd") return Array.from({ length: Math.ceil(total / 2) }, (_, i) => i * 2);
  if (s === "pares" || s === "even") return Array.from({ length: Math.floor(total / 2) }, (_, i) => i * 2 + 1);
  const pages: number[] = [];
  const seen = new Set<number>();
  for (const part of s.split(",")) {
    if (!part.trim()) continue;
    const m = RANGE_RE.exec(part);
    if (!m || (m[1] === undefined && m[3] === undefined))
      throw new ToolError("INVALID_OPTIONS", `range_invalid:${part.trim().slice(0, 30)}`);
    const [, startS, dash, endS] = m;
    let start: number;
    let end: number;
    if (dash === undefined) {
      start = end = Number(startS);
    } else {
      start = startS ? Number(startS) : 1;
      end = endS ? Number(endS) : total;
    }
    if (start < 1 || end < start) throw new ToolError("INVALID_OPTIONS", `range_invalid:${part.trim().slice(0, 30)}`);
    for (let p = start; p <= Math.min(end, total); p += 1) {
      if (!seen.has(p - 1)) {
        seen.add(p - 1);
        pages.push(p - 1);
      }
    }
  }
  if (!pages.length) throw new ToolError("INVALID_OPTIONS", `range_empty:${total}`);
  return pages;
}

const ORDER_PART_RE = /^\s*(\d+)\s*(?:-\s*(\d+)\s*)?$/;
/** Más páginas que estas en un orden no caben en ningún plan; sin conocer el documento, es el tope. */
export const MAX_ORDER_PAGES = 100_000;

/**
 * Orden de páginas de organizar-pdf: «3, 1-2, 9-7» → [3, 1, 2, 9, 8, 7] (desde 1). A diferencia de los rangos de
 * `parsePageRanges`, el orden se respeta tal cual: una página puede repetirse y «9-7» va hacia atrás. Lo que no es un
 * número ni un rango cerrado da INVALID_OPTIONS: antes se descartaba sin avisar y esas páginas desaparecían.
 */
export function parsePageOrder(spec: string, total = MAX_ORDER_PAGES): number[] {
  const pages: number[] = [];
  for (const part of spec.split(",")) {
    if (!part.trim()) continue;
    const m = ORDER_PART_RE.exec(part);
    if (!m) throw new ToolError("INVALID_OPTIONS", `order_invalid:${part.trim().slice(0, 30)}`);
    const start = Number(m[1]);
    const end = m[2] === undefined ? start : Number(m[2]);
    if (start < 1 || end < 1) throw new ToolError("INVALID_OPTIONS", `order_invalid:${part.trim().slice(0, 30)}`);
    // Antes de desplegar el rango: «1-99999999» no llega a crear la lista.
    if (Math.max(start, end) > total || pages.length + Math.abs(end - start) + 1 > MAX_ORDER_PAGES)
      throw new ToolError("INVALID_OPTIONS", `page_missing:${Math.max(start, end)}>${total}`);
    const step = end >= start ? 1 : -1;
    for (let p = start; p !== end + step; p += step) pages.push(p);
  }
  return pages;
}

/** Valida un rango sin conocer el total (para la interfaz). */
export function isValidRangeSyntax(spec: string): boolean {
  const s = spec.trim().toLowerCase();
  if (!s || ["todas", "all", "impares", "odd", "pares", "even"].includes(s)) return true;
  return s.split(",").every((part) => {
    if (!part.trim()) return true;
    const m = RANGE_RE.exec(part);
    if (!m || (m[1] === undefined && m[3] === undefined)) return false;
    const start = m[1] ? Number(m[1]) : 1;
    const end = m[3] ? Number(m[3]) : Infinity;
    return start >= 1 && end >= start;
  });
}
