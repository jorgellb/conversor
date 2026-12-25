// comparar-pdf (A.7): diferencias palabra a palabra con diff-match-patch. Sin pdf-lib: la usa también la web.
import DiffMatchPatch from "diff-match-patch";

import type { TextChar } from "./pdfium";
import { LINE_HYPHEN, boxesToAreas, foldChar, type Area, type PageText } from "./textsearch";

export interface WordToken {
  text: string;
  norm: string;
  page: number;
  chars: TextChar[];
}

export interface CompareOptions {
  ignorar_mayusculas_espacios: boolean;
}

export interface Change {
  kind: "added" | "removed" | "changed" | "moved";
  a: { page: number; text: string; areas: Area[] } | null;
  b: { page: number; text: string; areas: Area[] } | null;
}

/** Si en esas páginas hay algo que comparar: un escaneo sin texto no es «igual» a otro. */
export const hasText = (pages: PageText[]): boolean => pages.some(({ chars }) => chars.some((c) => c.ch.trim()));

const ASCII = /^[\x20-\x7e]*$/;

/** Palabras con su página y las cajas de sus caracteres. */
export function tokenize(pages: PageText[], o: CompareOptions): WordToken[] {
  const tokens: WordToken[] = [];
  for (const { page, chars } of pages) {
    let cur: TextChar[] = [];
    const flush = () => {
      if (!cur.length) return;
      const text = cur.map((c) => c.ch).join("");
      // «ﬁ» y «fi» son lo mismo, y el guion blando no se ve.
      const plain = ASCII.test(text) ? text : text.normalize("NFKC").replace(/\u00AD/g, "");
      tokens.push({
        text,
        norm: o.ignorar_mayusculas_espacios ? Array.from(plain, foldChar).join("") : plain,
        page,
        chars: cur,
      });
      cur = [];
    };
    for (const c of chars) {
      if (!c.ch || /\s/.test(c.ch)) flush();
      else cur.push(c);
    }
    flush();
  }
  return tokens;
}

/** Las palabras partidas al final de un renglón, enteras: con su guion si así está escrita en otro sitio o si une dos palabras. */
function joinHyphens(tokens: WordToken[]): void {
  const broken = tokens.filter((t) => t.norm.includes(LINE_HYPHEN));
  if (!broken.length) return;
  const words = new Set(tokens.map((t) => t.norm));
  for (const t of broken) {
    const [joined, compound] = ["", "-"].map((h) => t.norm.replaceAll(LINE_HYPHEN, h));
    const halves = t.norm.split(LINE_HYPHEN);
    const twoWords = halves.every((h) => h.length >= 4 && words.has(h));
    const hyphen = !words.has(joined) && (words.has(compound) || twoWords) ? "-" : "";
    t.norm = hyphen ? compound : joined;
    t.text = t.text.replaceAll(LINE_HYPHEN, hyphen);
  }
}

/** Renglones por arriba y por abajo de cada página entre los que se buscan las cabeceras y los pies. */
const EDGE_LINES = 2;
/** Lo que cambia de altura como mucho una cabecera de una página a otra, en puntos. */
const SAME_HEIGHT = 4;

/** Delante de lo que se pone por un número de página: no coincide con ninguna palabra. */
const PAGE_NUMBER = "\u0000";

interface EdgeLine {
  tokens: WordToken[];
  key: string;
  y: number;
}

function edgeLines(tokens: WordToken[]): EdgeLine[] {
  const pages = new Map<number, { y: number; height: number; tokens: WordToken[] }[]>();
  for (const t of tokens) {
    let [top, bottom] = [Infinity, -Infinity];
    for (const { box } of t.chars) {
      if (!box) continue;
      if (box[1] < top) top = box[1];
      if (box[3] > bottom) bottom = box[3];
    }
    if (top > bottom) continue;
    const y = (top + bottom) / 2;
    let lines = pages.get(t.page);
    if (!lines) pages.set(t.page, (lines = []));
    const line = lines.findLast((l) => Math.abs(l.y - y) <= Math.max(l.height, bottom - top) / 2);
    if (line) line.tokens.push(t);
    else lines.push({ y, height: bottom - top, tokens: [t] });
  }
  return [...pages.values()].flatMap((lines) => {
    lines.sort((a, b) => a.y - b.y);
    const edge = lines.length <= 2 * EDGE_LINES ? lines : [...lines.slice(0, EDGE_LINES), ...lines.slice(-EDGE_LINES)];
    return edge.map((l) => ({
      tokens: l.tokens,
      y: l.y,
      key: l.tokens.map((t) => t.norm.replace(/\d+/g, "#")).join(" "),
    }));
  });
}

/** Lo que es cada número de una cabecera: el de la página (con lo que se lleva con ella), el total de páginas o parte del texto. */
type Numeral = { kind: "page"; offset: number } | { kind: "total" } | { kind: "text" };

interface Repeated {
  lines: EdgeLine[];
  numerals: Numeral[];
}

const pagesOf = (lines: EdgeLine[]): number => new Set(lines.map((l) => l.tokens[0].page)).size;

/** `null` si algún número cambia sin ser el de la página: «Total 1.250 €» al final de cada hoja no es un pie, es contenido. */
function numeralsOf(lines: EdgeLine[], pageCount: number): Numeral[] | null {
  const rows = lines.map((l) => ({
    page: l.tokens[0].page + 1,
    values: l.tokens.flatMap((t) => (t.norm.match(/\d+/g) ?? []).map(Number)),
  }));
  const out: Numeral[] = [];
  for (const [n, value] of rows[0].values.entries()) {
    const offset = value - rows[0].page;
    if (rows.every((r) => r.values[n] === value)) out.push({ kind: "text" });
    else if (rows.every((r) => r.values[n] - r.page === offset)) out.push({ kind: "page", offset });
    else return null;
  }
  return out.some((k) => k.kind === "page")
    ? out.map((k, n) => (k.kind === "text" && rows[0].values[n] === pageCount ? { kind: "total" } : k))
    : out;
}

/** Los renglones del borde que se repiten a la misma altura en varias páginas. */
function repeatedLines(lines: EdgeLine[], pageCount: number): Map<string, Repeated> {
  const out = new Map<string, Repeated>();
  const groups = new Map<string, EdgeLine[]>();
  for (const l of lines) {
    const group = groups.get(l.key);
    if (group) group.push(l);
    else groups.set(l.key, [l]);
  }
  for (const [key, all] of groups) {
    const same = all.filter((l) =>
      all.some((m) => m.tokens[0].page !== l.tokens[0].page && Math.abs(m.y - l.y) <= SAME_HEIGHT),
    );
    const numerals = same.length ? numeralsOf(same, pageCount) : null;
    if (numerals) out.set(key, { lines: same, numerals });
  }
  return out;
}

interface Side {
  /** Las palabras sin las cabeceras ni los pies. */
  body: WordToken[];
  /** Las de las cabeceras y los pies, una vez cada una. */
  once: WordToken[];
}

/**
 * Aparta de los dos documentos las cabeceras y los pies para compararlos una vez y no una por página (D-442). Cada uno se queda con
 * las palabras de la primera página en la que sale, con una marca en lugar del número de página: si el texto se recoloca, «Página 2
 * de 3» no es un cambio.
 */
function splitFurniture(tokens: [WordToken[], WordToken[]], pageCounts: [number, number]): [Side, Side] {
  const lines = tokens.map(edgeLines);
  const own = lines.map((l, side) => repeatedLines(l, pageCounts[side]));
  const find = (side: number, key: string): Repeated | null => {
    const mine = own[side].get(key);
    if (mine) return mine;
    // En un documento de una página, el pie que en el otro se repite.
    const other = own[1 - side].get(key);
    const alone = other && /\p{L}/u.test(key) ? lines[side].filter((l) => l.key === key) : [];
    return other && alone.length ? { lines: alone, numerals: other.numerals } : null;
  };
  const split = (side: number): Side => {
    const skip = new Set<WordToken>();
    const once: WordToken[] = [];
    for (const key of new Set(lines[side].map((l) => l.key))) {
      const [mine, other] = [find(side, key), find(1 - side, key)];
      if (!mine) continue;
      // Si falta en alguna página más que en el otro documento, no es que el texto se haya recolocado: se ha quitado de ahí.
      const missing =
        pageCounts[side] - pagesOf(mine.lines) - (other ? pageCounts[1 - side] - pagesOf(other.lines) : 0);
      if (other && Math.abs(missing) > Math.abs(pageCounts[0] - pageCounts[1])) continue;
      for (const t of mine.lines.flatMap((l) => l.tokens)) skip.add(t);
      let n = 0;
      for (const t of mine.lines[0].tokens) {
        const norm = t.norm.replace(/\d+/g, (digits) => {
          const numeral = mine.numerals[n++];
          if (numeral.kind === "page" && Number(digits) - t.page - 1 === numeral.offset)
            return `${PAGE_NUMBER}${numeral.offset}`;
          return numeral.kind === "total" && Number(digits) === pageCounts[side] ? `${PAGE_NUMBER}total` : digits;
        });
        once.push({ ...t, norm });
      }
    }
    return { body: tokens[side].filter((t) => !skip.has(t)), once };
  };
  return [split(0), split(1)];
}

function span(tokens: WordToken[]): { page: number; text: string; areas: Area[] } | null {
  if (!tokens.length) return null;
  const page = tokens[0].page;
  const same = tokens.filter((t) => t.page === page);
  return {
    page,
    text: tokens.map((t) => t.text).join(" "),
    areas: boxesToAreas(
      page,
      same.flatMap((t) => t.chars),
    ),
  };
}

interface Edit {
  removed: WordToken[];
  added: WordToken[];
}

/** Diferencias palabra a palabra con diff-match-patch. */
function diffWords(ta: WordToken[], tb: WordToken[]): Edit[] {
  // Cada palabra que está en los dos se codifica como un carácter (como diff_linesToChars). Las que solo están en uno no casan con
  // nada, así que comparten el suyo: con un código para cada una, a un documento muy largo se le acababan.
  const inB = new Set(tb.map((t) => t.norm));
  const codes = new Map<string, string>();
  let next = 0x100;
  for (const { norm } of ta) {
    if (!inB.has(norm) || codes.has(norm)) continue;
    if (next === 0xd800) next = 0xe000;
    codes.set(norm, next <= 0xfffd ? String.fromCharCode(next++) : "\uFFFE");
  }
  const encode = (tokens: WordToken[], alone: string) => tokens.map((t) => codes.get(t.norm) ?? alone).join("");
  const dmp = new DiffMatchPatch();
  dmp.Diff_Timeout = 5;
  // Cada carácter es ya una palabra: sin limpieza semántica, que juntaría cambios separados por palabras cortas.
  const edits: Edit[] = [];
  let [ia, ib] = [0, 0];
  let open: Edit | null = null;
  for (const [op, data] of dmp.diff_main(encode(ta, "\u0001"), encode(tb, "\u0002"), false)) {
    if (op === 0) {
      ia += data.length;
      ib += data.length;
      open = null;
      continue;
    }
    if (!open) edits.push((open = { removed: [], added: [] }));
    if (op === -1) open.removed.push(...ta.slice(ia, (ia += data.length)));
    else open.added.push(...tb.slice(ib, (ib += data.length)));
  }
  return edits;
}

/** Un cambio no cruza páginas: lo que cae en páginas anteriores se separa como añadido o borrado. */
function splitPages({ removed, added }: Edit): Edit[] {
  const byPage = (tokens: WordToken[]) =>
    tokens.reduce<WordToken[][]>((groups, t) => {
      const last = groups[groups.length - 1];
      if (last && last[0].page === t.page) last.push(t);
      else groups.push([t]);
      return groups;
    }, []);
  const [rg, ag] = [byPage(removed), byPage(added)];
  const out: Edit[] = [];
  while (rg.length > (ag.length ? 1 : 0)) out.push({ removed: rg.shift()!, added: [] });
  while (ag.length > (rg.length ? 1 : 0)) out.push({ removed: [], added: ag.shift()! });
  if (rg.length && ag.length) out.push({ removed: rg[0], added: ag[0] });
  return out;
}

/** Palabras que ha de tener como poco un trozo para decir que se ha movido, y las que tienen que coincidir. */
const MOVED_WORDS = 6;
const MOVED_SHARE = 0.8;

/** Lo que falta en un sitio y está casi igual en otro no se ha borrado ni añadido: se ha movido. */
function pairMoves(edits: Edit[]): (Edit & { moved?: boolean })[] {
  const count = (tokens: WordToken[]) => {
    const words = new Map<string, number>();
    for (const t of tokens) words.set(t.norm, (words.get(t.norm) ?? 0) + 1);
    return words;
  };
  const free = edits
    .filter((e) => !e.removed.length && e.added.length >= MOVED_WORDS)
    .map((edit) => ({ edit, words: count(edit.added), used: false }));
  const gone = new Set<Edit>();
  const out = edits.map((e) => {
    if (e.added.length || e.removed.length < MOVED_WORDS) return e;
    const words = count(e.removed);
    let best: (typeof free)[number] | null = null;
    let bestShare = MOVED_SHARE;
    for (const f of free) {
      const [short, long] = [e.removed.length, f.edit.added.length].sort((x, y) => x - y);
      if (f.used || short < long * bestShare) continue;
      let shared = 0;
      for (const [w, n] of words) shared += Math.min(n, f.words.get(w) ?? 0);
      if (shared >= long * bestShare) [best, bestShare] = [f, shared / long];
    }
    if (!best) return e;
    best.used = true;
    gone.add(best.edit);
    return { removed: e.removed, added: best.edit.added, moved: true };
  });
  return out.filter((e) => !gone.has(e));
}

/** Diferencias palabra a palabra: añadido, borrado, cambiado y movido, con sus zonas en A y en B. */
export function compareTexts(a: PageText[], b: PageText[], o: CompareOptions): Change[] {
  const [ta, tb] = [tokenize(a, o), tokenize(b, o)];
  joinHyphens([...ta, ...tb]);
  const [fa, fb] = splitFurniture([ta, tb], [a.length, b.length]);
  const edits = pairMoves(diffWords(fa.body, fb.body).flatMap(splitPages));
  return [...diffWords(fa.once, fb.once).flatMap(splitPages), ...edits].map((e) => ({
    kind: "moved" in e && e.moved ? "moved" : !e.added.length ? "removed" : !e.removed.length ? "added" : "changed",
    a: span(e.removed),
    b: span(e.added),
  }));
}
