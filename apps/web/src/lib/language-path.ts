// Ruta de la misma página en el otro idioma, para el selector de idioma (cliente). Sin importar el registro: el mapa de
// slugs llega de la cabecera (lib/site.ts, `languageSlugs`).
import type { Locale } from "@/i18n/routing";

/**
 * `slugs` lleva, para cada página del idioma de la ruta, su slug en el otro idioma (`unir-pdf` → `merge-pdf`). La
 * portada va a la otra portada, y lo que no está en el mapa (una página que no existe, una ruta de varios tramos), a la
 * portada del otro idioma.
 */
export function otherLanguagePath(pathname: string, slugs: Record<string, string>): string {
  const match = /^\/(es|en)(?:\/([^/]+))?\/?$/.exec(pathname);
  const other: Locale = pathname.startsWith("/en") ? "es" : "en";
  const slug = match?.[2];
  if (!slug) return `/${other}`;
  const target = Object.hasOwn(slugs, slug) ? slugs[slug] : undefined;
  return target ? `/${other}/${target}` : `/${other}`;
}
