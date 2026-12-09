// Índice de herramientas para buscar en el navegador (D-312): se pide a /api/search la primera vez que hace falta y se
// comparte entre el buscador de la cabecera y el de la portada, así que no va en el HTML de ninguna página.
import type { SearchTool } from "./search-index";

export type SearchIndex = { tools: SearchTool[]; popular: string[] };

const indexes = new Map<string, Promise<SearchIndex>>();

export function loadSearchIndex(locale: string): Promise<SearchIndex> {
  const pending = indexes.get(locale);
  if (pending) return pending;
  const next: Promise<SearchIndex> = fetch(`/api/search/${locale}`).then((r) =>
    r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
  );
  indexes.set(locale, next);
  // Si falla, el siguiente intento vuelve a pedirlo.
  next.catch(() => indexes.delete(locale));
  return next;
}
