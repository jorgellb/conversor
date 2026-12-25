// Búsqueda de texto y de patrones (DNI/NIE, IBAN, correo y teléfono) sobre el texto que extrae PDFium (A.6).
import type { TextChar } from "./pdfium";

export interface Area {
  page: number;
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface PageText {
  page: number;
  chars: TextChar[];
}

export interface Match {
  page: number;
  text: string;
  areas: Area[];
}

export const PATTERNS = {
  dni: /\b\d{8}[\s-]?[A-HJ-NP-TV-Z]\b/gi,
  nie: /\b[XYZ][\s-]?\d{7}[\s-]?[A-HJ-NP-TV-Z]\b/gi,
  iban: /\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b/g,
  email: /[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi,
  // Teléfono español (9 cifras que empiezan por 6, 7, 8 o 9) o internacional con «+». Sin letras ni cifras pegadas,
  // así no casa con el DNI ni con los grupos de cuatro cifras del IBAN.
  telefono: /(?<![\w+])(?:\+\d{1,3}[\s.-]?\d(?:[\s.-]?\d){6,11}|[6789](?:[\s.-]?\d){8})(?![\w])/g,
} as const;

export type PatternName = keyof typeof PATTERNS;

/** Minúsculas y sin tildes, carácter a carácter, para que los índices coincidan con los del texto original. */
export function foldChar(ch: string): string {
  const folded = ch
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
  return folded.length === 1 ? folded : ch.toLowerCase().slice(0, 1) || " ";
}

/** Une las cajas de los caracteres de una coincidencia, una por línea, con un pequeño margen. */
export function boxesToAreas(page: number, chars: TextChar[], pad = 1): Area[] {
  const boxes = chars.map((c) => c.box).filter((b): b is [number, number, number, number] => b !== null);
  const lines: [number, number, number, number][] = [];
  for (const b of boxes) {
    const mid = (b[1] + b[3]) / 2;
    const line = lines.find((l) => mid >= l[1] - 1 && mid <= l[3] + 1);
    if (line) {
      line[0] = Math.min(line[0], b[0]);
      line[1] = Math.min(line[1], b[1]);
      line[2] = Math.max(line[2], b[2]);
      line[3] = Math.max(line[3], b[3]);
    } else {
      lines.push([...b]);
    }
  }
  return lines.map(([x0, y0, x1, y1]) => ({
    page,
    x: x0 - pad,
    y: y0 - pad,
    width: x1 - x0 + 2 * pad,
    height: y1 - y0 + 2 * pad,
  }));
}

/** El guion con el que se parte una palabra al final del renglón: PDFium lo da como U+0002 y sin el salto. */
export const LINE_HYPHEN = "\u0002";
const HYPHEN = /[-\u00AD\u2010]/;
const isSpace = (ch: string) => !ch || /\s/.test(ch);

export interface PageString {
  text: string;
  /** El carácter de la página de cada letra de `text`. */
  at: number[];
}

/**
 * El texto de una página para buscar en él (D-441): los saltos de renglón y los espacios seguidos cuentan como uno, porque una
 * frase sigue en el renglón de abajo. Si hay palabras partidas al final de un renglón sale dos veces, sin el guion
 * («transduc-tion») y con él («físico-químico»): en el PDF no se distinguen.
 */
export function pageStrings(chars: TextChar[]): PageString[] {
  const build = (hyphen: string) => {
    const at: number[] = [];
    let text = "";
    let word = ""; // la última, que con un salto detrás puede seguir en el renglón de abajo
    let broken = false;
    for (let i = 0; i < chars.length; i += 1) {
      const ch = chars[i].ch.slice(0, 1);
      if (isSpace(ch)) {
        let end = i;
        let newline = false;
        for (; end < chars.length && isSpace(chars[end].ch); end += 1) newline ||= /[\r\n]/.test(chars[end].ch);
        const next = chars[end]?.ch ?? "";
        // Un correo se parte sin guion, por la arroba o detrás de un punto.
        const glued = newline && (word.endsWith("@") || next === "@" || (/[._-]$/.test(word) && word.includes("@")));
        if (newline && HYPHEN.test(word.slice(-1)) && word.length > 1 && /[\p{L}\p{N}]/u.test(next)) {
          broken = true;
          text = text.slice(0, -1) + hyphen;
          word = word.slice(0, -1) + hyphen;
          if (!hyphen) at.pop();
        } else if (!glued) {
          text += " ";
          word = "";
          at.push(i);
        }
        i = end - 1;
        continue;
      }
      if (ch === "\u00AD") continue;
      if (ch === LINE_HYPHEN) broken = true;
      const out = ch === LINE_HYPHEN ? hyphen : ch;
      text += out;
      word += out;
      if (out) at.push(i);
    }
    return { text, at, broken };
  };
  const joined = build("");
  return joined.broken ? [joined, build("-")] : [joined];
}

/** Todas las apariciones de `re` (con «g») en una página, en su orden y una vez cada una: [primer carácter, último, texto]. */
export function findIn(
  chars: TextChar[],
  re: RegExp,
  fold: boolean,
): { from: number; to: number; text: string; page: PageString; start: number }[] {
  const seen = new Set<string>();
  return pageStrings(chars)
    .flatMap((page) =>
      Array.from((fold ? Array.from(page.text, foldChar).join("") : page.text).matchAll(re), (m) => {
        const start = m.index ?? 0;
        const [from, to] = [page.at[start], page.at[start + m[0].length - 1] + 1];
        return { from, to, text: page.text.slice(start, start + m[0].length), page, start };
      }),
    )
    .filter(({ from, to, text }) => text.trim() && !seen.has(`${from}:${to}`) && seen.add(`${from}:${to}`))
    .sort((a, b) => a.from - b.from);
}

export const escapeRe = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Lo escrito por la persona como expresión: sin distinguir mayúsculas ni tildes y con cualquier espacio entre palabras. */
export const foldedQuery = (query: string) => Array.from(query.trim().replace(/\s+/g, " "), foldChar).join("");

/** Todas las apariciones de un texto (sin distinguir mayúsculas ni tildes) o de una expresión regular. */
export function findMatches(pages: PageText[], query: string | RegExp): Match[] {
  const plain = typeof query === "string";
  if (plain && !query.trim()) return [];
  const re = plain
    ? new RegExp(escapeRe(foldedQuery(query)), "g")
    : new RegExp(query.source, query.flags.includes("g") ? query.flags : `${query.flags}g`);
  return pages.flatMap(({ page, chars }) =>
    findIn(chars, re, plain).map(({ from, to, text }) => ({
      page,
      text,
      areas: boxesToAreas(page, chars.slice(from, to)),
    })),
  );
}

export function findPattern(pages: PageText[], name: PatternName): Match[] {
  return findMatches(pages, PATTERNS[name]);
}

export interface TextRun {
  text: string;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  /** El siguiente tramo empieza en otra línea: al copiar se añade un salto. */
  endsLine: boolean;
}

/** Agrupa los caracteres de una página en tramos de la misma línea para la capa de texto seleccionable del lector. */
export function textRuns(chars: TextChar[]): TextRun[] {
  const runs: TextRun[] = [];
  let cur: TextRun | null = null;
  const close = (endsLine: boolean) => {
    if (cur && cur.text.trim()) runs.push({ ...cur, text: cur.text.replace(/\s+$/, ""), endsLine });
    cur = null;
  };
  for (const c of chars) {
    if (c.ch === "\r" || c.ch === "\n") {
      close(true);
      continue;
    }
    if (!c.box || /\s/.test(c.ch || " ")) {
      // Espacios (con caja plana o sin caja): un solo espacio dentro del tramo.
      if (cur && !cur.text.endsWith(" ") && /\s/.test(c.ch || " ")) {
        cur.text += " ";
        if (c.box) cur.x1 = Math.max(cur.x1, c.box[2]);
      }
      continue;
    }
    const [x0, y0, x1, y1] = c.box;
    const ch = c.ch === LINE_HYPHEN ? "-" : c.ch; // al copiar, el guion que se ve
    const h = Math.max(1, y1 - y0, cur ? (cur.y1 - cur.y0) * 0.5 : 0);
    if (cur) {
      const mid = (y0 + y1) / 2;
      const sameLine = mid >= cur.y0 - h * 0.25 && mid <= cur.y1 + h * 0.25;
      const gap = x0 - cur.x1;
      if (sameLine && gap > -h && gap < h * 2.5) {
        if (gap > h * 0.3 && !cur.text.endsWith(" ")) cur.text += " ";
        cur.text += ch;
        cur.x1 = Math.max(cur.x1, x1);
        cur.y0 = Math.min(cur.y0, y0);
        cur.y1 = Math.max(cur.y1, y1);
        continue;
      }
      close(!sameLine);
    }
    cur = { text: ch, x0, y0, x1, y1, endsLine: false };
  }
  close(true);
  return runs;
}
