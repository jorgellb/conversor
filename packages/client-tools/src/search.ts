// buscar-en-pdf (A.7): búsqueda en el texto de PDFium y exportación a CSV. Sin pdf-lib: la usa también la web.
import { ToolError } from "./tool-error";
import { boxesToAreas, escapeRe, findIn, foldedQuery, type Area, type PageText } from "./textsearch";

export interface SearchOptions {
  caseSensitive: boolean;
  wholeWord: boolean;
  regex: boolean;
}

export interface SearchHit {
  page: number;
  /** Texto encontrado y contexto alrededor (hasta 40 caracteres a cada lado). */
  text: string;
  before: string;
  after: string;
  areas: Area[];
}

/** Búsqueda en el texto de PDFium, con mayúsculas, palabra completa y expresión regular opcionales (A.7). */
export function searchText(pages: PageText[], query: string, o: SearchOptions): SearchHit[] {
  if (!query.trim()) return [];
  let source = o.regex ? query : escapeRe(o.caseSensitive ? query.trim().replace(/\s+/g, " ") : foldedQuery(query));
  if (o.wholeWord) source = `(?<![\\p{L}\\p{N}_])(?:${source})(?![\\p{L}\\p{N}_])`;
  let re: RegExp;
  try {
    re = new RegExp(source, `gu${o.caseSensitive ? "" : "i"}`);
  } catch {
    throw new ToolError("INVALID_OPTIONS", "regex_invalid");
  }
  // Sin distinguir mayúsculas se comparan también sin tildes, carácter a carácter (los índices no cambian).
  return pages.flatMap(({ page, chars }) =>
    findIn(chars, re, !o.caseSensitive && !o.regex).map(({ from, to, text, page: line, start }) => ({
      page,
      text,
      before: line.text.slice(Math.max(0, start - 40), start),
      after: line.text.slice(start + text.length, start + text.length + 40),
      areas: boxesToAreas(page, chars.slice(from, to)),
    })),
  );
}

/** Con «;» en español, que es como los separa su Excel, y con coma en inglés. */
export function hitsToCsv(rows: { file: string; hit: SearchHit }[], locale = "es"): string {
  const [header, separator] =
    locale === "en" ? [["file", "page", "text", "context"], ","] : [["archivo", "pagina", "texto", "contexto"], ";"];
  const cell = (v: string | number) => `"${String(v).replace(/"/g, '""').replace(/\s+/g, " ")}"`;
  const lines = [header.map(cell).join(separator)];
  for (const { file, hit } of rows)
    lines.push([file, hit.page + 1, hit.text, `${hit.before}${hit.text}${hit.after}`].map(cell).join(separator));
  return `﻿${lines.join("\r\n")}\r\n`;
}
