// Adónde redirige el proxy (src/proxy.ts) una dirección que no es la canónica, en un solo salto 308 (D-342 d):
// `/en/unir-pdf/` iba a `/en/unir-pdf` (barra final, la quitaba Next) y de ahí a `/en/merge-pdf` (la página), y
// `/es/Unir-PDF` daba 404. Solo cambia el camino; la consulta la conserva el proxy.
import { routing, type Locale } from "@/i18n/routing";

import { slugOf, toolBySlugEs } from "./registry";
import { languageSlugs } from "./site";

/** Slugs de cada idioma (herramientas, páginas fijas y apartados) → el de la misma página en el otro idioma. */
const SLUGS = Object.fromEntries(
  routing.locales.map((locale) => [locale, new Map(Object.entries(languageSlugs(locale)))]),
) as Record<Locale, Map<string, string>>;

/**
 * Slug de la página de `locale` a la que lleva el de la dirección: el mismo, el del otro idioma (/en/unir-pdf →
 * merge-pdf, como hacía la página, D-301), el de antes de cambiar de nombre (/es/redactar-pdf → censurar-pdf) o lo mismo en
 * minúsculas. Sin página, nada: lo demás (tokens, rutas que no son páginas) no se toca, ni sus mayúsculas.
 */
function pageSlug(slug: string, locale: Locale): string | undefined {
  const other: Locale = locale === "es" ? "en" : "es";
  for (const candidate of [slug, slug.toLowerCase()]) {
    if (SLUGS[locale].has(candidate)) return candidate;
    const translated = SLUGS[other].get(candidate);
    if (translated) return translated;
    const renamed = toolBySlugEs(candidate);
    if (renamed) return slugOf(renamed, locale);
  }
  return undefined;
}

/**
 * Camino canónico de `pathname`, o null si ya lo es. Quita la barra final en todas las rutas que pasan por el proxy (con
 * `skipTrailingSlashRedirect`, Next ya no lo hace) y, en `/{idioma}` y `/{idioma}/{slug}` de una página que existe,
 * pasa a minúsculas y al slug del idioma de la dirección.
 */
export function canonicalPath(pathname: string): string | null {
  const trimmed = pathname.replace(/\/+$/, "") || "/";
  const [, first = "", slug, ...rest] = trimmed.split("/");
  const locale = routing.locales.find((l) => l === first.toLowerCase());
  let target = trimmed;
  if (locale && slug === undefined) target = `/${locale}`;
  else if (locale && slug && !rest.length) {
    const page = pageSlug(slug, locale);
    if (page) target = `/${locale}/${page}`;
  }
  return target === pathname ? null : target;
}
