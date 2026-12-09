import type { MetadataRoute } from "next";

import { routing, type Locale } from "@/i18n/routing";
import { toolIndexable, toolLanguages } from "@/lib/page-metadata";
import { TOOLS } from "@/lib/registry";
import { CATEGORY_PAGES, categoryPath, pagePath, toolPath, webUrl, type StaticKey } from "@/lib/site";

export const dynamic = "force-dynamic";

const PUBLIC_PAGES: StaticKey[] = ["precios", "privacidad", "terminos", "avisoLegal", "ayuda", "contacto"];
/** Páginas índice, que se indexan (7.22): sin parámetros; las conversiones elegidas en la URL llevan noindex. */
const INDEX_PAGES: StaticKey[] = ["conversorPdf", "crearPdf", "convertirArchivo"];

/**
 * Un sitemap por idioma (8.2): /sitemap/es.xml y /sitemap/en.xml, y el índice en /sitemap.xml. Solo páginas
 * indexables (7.22). Sin `lastmod`: no hay una fecha fiable de cambio por página (la de la imagen de Docker cambia en
 * cada despliegue) y una fecha que no se corresponde hace que el buscador deje de fiarse de todas.
 */
export async function generateSitemaps() {
  return routing.locales.map((id) => ({ id }));
}

export default async function sitemap({ id }: { id: Promise<string> }): Promise<MetadataRoute.Sitemap> {
  const locale = (await id) as Locale;
  const base = webUrl();
  const other: Locale = locale === "es" ? "en" : "es";
  // Los mismos hreflang que la página (lib/page-metadata.ts): sin el idioma cuya versión no se indexa.
  const entry = (path: string, otherPath: string, languages: readonly Locale[] = routing.locales) => {
    const paths: Record<string, string> = { [locale]: path, [other]: otherPath };
    const links: Record<string, string> = {};
    for (const lang of routing.locales) if (languages.includes(lang)) links[lang] = `${base}${paths[lang]}`;
    const fallback = languages.includes("es") ? "es" : languages[0];
    links["x-default"] = `${base}${paths[fallback]}`;
    return { url: `${base}${path}`, alternates: { languages: links } };
  };
  const items: MetadataRoute.Sitemap = [entry(`/${locale}`, `/${other}`)];
  for (const key of [...PUBLIC_PAGES, ...INDEX_PAGES]) items.push(entry(pagePath(locale, key), pagePath(other, key)));
  // Apartados de categoría (D-271).
  for (const id of Object.keys(CATEGORY_PAGES)) items.push(entry(categoryPath(locale, id), categoryPath(other, id)));
  // La misma regla que el robots de cada página; los alias (D-55) no, su canonical es otra.
  for (const tool of TOOLS) {
    if (tool.canonical_of || !toolIndexable(tool, locale)) continue;
    items.push(entry(toolPath(locale, tool), toolPath(other, tool), toolLanguages(tool)));
  }
  return items;
}
