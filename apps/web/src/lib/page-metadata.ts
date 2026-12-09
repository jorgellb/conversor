// Metadatos de la portada y de cada página de /[locale]/[slug] (título, descripción, canonical, hreflang, robots y lo
// que leen las redes). Fuera de page.tsx para que test/metadata.test.ts los compruebe en todas las páginas, y para que
// el sitemap use la misma regla de indexación que las páginas.
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { routing, type Locale } from "@/i18n/routing";
import { contentReady } from "./content";
import { converterRoute } from "./converter-route";
import { formatName } from "./conversions";
import { disabledByEnv } from "./flags";
import { notFoundMetadata, openGraph, pageText } from "./page-text";
import { slugOf, toolBySlugEs, type ToolSpec } from "./registry";
import { alternatePaths, PRIVATE_PAGES, webUrl } from "./site";

/**
 * Se indexa con contenido completo y revisado (7.22), lanzada y encendida. Un alias (D-55) sigue a su herramienta: su
 * canonical ya la señala, y con noindex serían señales contrarias; el sitemap lo deja fuera.
 */
export function toolIndexable(tool: ToolSpec, locale: Locale): boolean {
  const target = (tool.canonical_of && toolBySlugEs(tool.canonical_of)) || tool;
  return (
    target.indexable &&
    target.launch &&
    !disabledByEnv(tool.slug_es) &&
    !disabledByEnv(target.slug_es) &&
    contentReady(locale, target.slug_es)
  );
}

/** Un alias apunta a la página canónica de su herramienta (y a sus versiones en cada idioma). */
function canonicalSlug(tool: ToolSpec, locale: Locale): string {
  const target = tool.canonical_of ? toolBySlugEs(tool.canonical_of) : undefined;
  return slugOf(target ?? tool, locale);
}

/**
 * Canonical y hreflang absolutos, con el slug de cada idioma; x-default, la versión en español (o la que haya).
 * `only` deja fuera los idiomas cuya versión no se indexa: un hreflang hacia una página con noindex no vale.
 */
export function alternates(locale: Locale, slug?: string, only: readonly Locale[] = routing.locales) {
  const alt = alternatePaths(locale, slug);
  const base = webUrl();
  const languages: Record<string, string> = {};
  for (const lang of routing.locales) if (only.includes(lang)) languages[lang] = `${base}${alt[lang]}`;
  const fallback = only.includes("es") ? "es" : only[0];
  if (fallback) languages["x-default"] = `${base}${alt[fallback]}`;
  return { canonical: `${base}${alt[locale]}`, languages };
}

/** Idiomas en los que se indexa la herramienta (el contenido se revisa por idioma, 7.22). */
export function toolLanguages(tool: ToolSpec): Locale[] {
  return routing.locales.filter((lang) => toolIndexable(tool, lang));
}

export async function homeMetadata(locale: Locale): Promise<Metadata> {
  const t = await getTranslations({ locale, namespace: "meta" });
  const links = alternates(locale);
  return {
    alternates: links,
    openGraph: openGraph(locale, t("homeTitle"), t("homeDescription"), links.canonical),
  };
}

export async function slugMetadata(
  locale: Locale,
  slug: string,
  search: Record<string, string | string[] | undefined>,
): Promise<Metadata> {
  const text = await pageText(locale, slug);
  // La página llama a notFound() (o redirige): sin metadatos propios, al hidratar salía el título de la portada.
  if (!text) return notFoundMetadata(locale);
  if (text.kind === "tool") {
    const indexable = toolIndexable(text.tool, locale);
    // Indexable, el hreflang solo lleva los idiomas en los que también se indexa; con noindex no cuenta y van los dos.
    const links = alternates(
      locale,
      canonicalSlug(text.tool, locale),
      indexable ? toolLanguages(text.tool) : routing.locales,
    );
    return {
      title: text.metaTitle,
      description: text.metaDescription,
      alternates: links,
      robots: indexable ? undefined : { index: false, follow: true },
      openGraph: openGraph(locale, text.metaTitle, text.metaDescription, links.canonical),
    };
  }
  if (text.kind === "category") {
    const links = alternates(locale, slug);
    return {
      title: text.metaTitle,
      description: text.description,
      alternates: links,
      openGraph: openGraph(locale, text.metaTitle, text.description, links.canonical),
    };
  }
  const { key } = text;
  const title = text.metaTitle ?? text.title;
  if (key === "convertirArchivo") {
    // 7.22: la página se indexa; un enlace con una conversión (?de=bmp&a=ico), exista o no, lleva noindex y no apunta
    // con canonical a la página: noindex y canonical juntos son señales contrarias. Otros parámetros (utm_…) no cuentan.
    const tf = await getTranslations({ locale, namespace: "fileConverter" });
    const route = converterRoute(search);
    const shared = search.de !== undefined || search.a !== undefined;
    const routeTitle = route ? tf("routeTitle", { from: formatName(route.from), to: formatName(route.to) }) : title!;
    if (shared)
      return {
        title: routeTitle,
        description: text.description,
        openGraph: openGraph(locale, routeTitle, text.description),
        robots: { index: false, follow: true },
      };
    const links = alternates(locale, slug);
    return {
      title: routeTitle,
      description: text.description,
      alternates: links,
      openGraph: openGraph(locale, routeTitle, text.description, links.canonical),
    };
  }
  // Cuenta, pago, administración, firmante…: ni se indexan ni se siguen, y sin canonical ni hreflang, que con noindex
  // son señales contrarias.
  if (PRIVATE_PAGES.includes(key))
    return {
      ...(title ? { title, openGraph: openGraph(locale, title, text.description) } : {}),
      ...(text.description ? { description: text.description } : {}),
      robots: { index: false, follow: false },
    };
  const links = alternates(locale, slug);
  return {
    ...(title ? { title, openGraph: openGraph(locale, title, text.description, links.canonical) } : {}),
    ...(text.description ? { description: text.description } : {}),
    alternates: links,
  };
}
