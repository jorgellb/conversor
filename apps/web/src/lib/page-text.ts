// Título y descripción de cada página de /[locale]/[slug]: los usan sus metadatos y la imagen que sale al compartir el
// enlace (D-311), para que digan lo mismo.
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { LEGAL } from "@/components/legal";
import type { Locale } from "@/i18n/routing";
import { passPricing } from "./pass";
import { clientSpec, findTool, nameOf, PLANS, summaryOf, type ToolSpec } from "./registry";
import { categoryOfSlug, SITE_NAME, staticKeyOf, type StaticKey } from "./site";

/** Páginas índice con un título para el buscador más largo que su `h1` («Conversor PDF»), en `meta.pageTitles`. */
const META_TITLES: Partial<Record<StaticKey, true>> = { conversorPdf: true, crearPdf: true, convertirArchivo: true };

/** Título (y descripción) de las demás páginas fijas, de sus propios mensajes; las legales, de legal.ts (D-277). */
const PAGE_TITLES: Partial<Record<StaticKey, [namespace: string, title: string, description?: string]>> = {
  precios: ["pricing", "metaTitle", "intro"],
  pase: ["pass", "eyebrow"],
  cuenta: ["account", "title"],
  admin: ["admin", "title"],
  entrar: ["auth", "signInTitle"],
  registro: ["auth", "signUpTitle"],
  recuperar: ["auth", "forgotTitle"],
  nuevaContrasena: ["auth", "resetTitle"],
  ayuda: ["help", "title", "description"],
  contacto: ["contact", "title", "description"],
};

/**
 * `title` y `description` son los de la página (su `h1` y su entradilla) y los de la imagen; `metaTitle` y
 * `metaDescription`, si los hay, los del buscador: «Unir PDF | Marca» (24 caracteres) y «Junta varios PDF en uno.» se
 * quedaban cortos para lo que enseña un resultado de búsqueda.
 */
export type PageText =
  | { kind: "tool"; tool: ToolSpec; title: string; description: string; metaTitle: string; metaDescription: string }
  | { kind: "category"; category: string; title: string; description: string; metaTitle: string }
  | { kind: "page"; key: StaticKey; title?: string; description?: string; metaTitle?: string };

/** Lo que cabe en un resultado de búsqueda antes de que lo corte (aproximado, en caracteres). */
export const TITLE_MAX = 65;
export const DESCRIPTION_MAX = 160;

/** El primero que cabe con « | marca» (la plantilla del layout); si ninguno, el último, que es el más corto. */
function fitTitle(candidates: string[]): string {
  return candidates.find((c) => `${c} | ${SITE_NAME}`.length <= TITLE_MAX) ?? candidates[candidates.length - 1];
}

/** Título y descripción de una herramienta para el buscador: dónde se hace y lo que cuesta, como dice la página. */
async function toolMeta(tool: ToolSpec, locale: Locale) {
  const t = await getTranslations({ locale, namespace: "meta" });
  const name = nameOf(tool, locale);
  const summary = summaryOf(tool, locale).trim();
  const pricing = passPricing(clientSpec(tool, locale));
  const local = tool.where === "client" && pricing === "free";
  const kind = local ? (tool.inputs.length ? "local" : "localNoFiles") : pricing === "free" ? "free" : "pass";
  // «Extraer archivo online» ya lo lleva en el nombre: sin «online online».
  const titled = (key: string) => t(key, { name }).replace(/(\bonline\b.*) online\b/i, "$1");
  const metaTitle = fitTitle([
    titled(`toolTitle.${kind}`),
    titled(pricing === "free" ? "toolTitle.shortFree" : "toolTitle.short"),
    name,
  ]);
  const sentence = /[.!?…]$/.test(summary) ? summary : `${summary}.`;
  const values = { summary: sentence, hours: Number(PLANS.anon.retention_hours) };
  const variant = pricing === "mixed" ? "mixed" : kind;
  const metaDescription = [
    t(`toolDescription.${variant}`, values),
    t(`toolDescriptionShort.${variant}`, values),
    sentence,
  ].find((d) => d.length <= DESCRIPTION_MAX)!;
  return { metaTitle, metaDescription };
}

export async function pageText(locale: Locale, slug: string): Promise<PageText | null> {
  const tool = findTool(slug, locale);
  if (tool)
    return {
      kind: "tool",
      tool,
      title: nameOf(tool, locale),
      description: summaryOf(tool, locale),
      ...(await toolMeta(tool, locale)),
    };
  const category = categoryOfSlug(slug, locale);
  if (category) {
    const tc = await getTranslations({ locale, namespace: "categoryPage" });
    const meta = await getTranslations({ locale, namespace: "meta" });
    return {
      kind: "category",
      category,
      title: tc(`titles.${category}`),
      description: tc(`descriptions.${category}`),
      metaTitle: meta(`categoryTitles.${category}`),
    };
  }
  const key = staticKeyOf(slug, locale);
  if (!key) return null;
  const namespace =
    key === "crearPdf"
      ? "createPdf"
      : key === "conversorPdf"
        ? "converter"
        : key === "convertirArchivo"
          ? "fileConverter"
          : key === "firmarDocumento"
            ? "signerPage"
            : null;
  const text: { kind: "page"; key: StaticKey; title?: string; description?: string; metaTitle?: string } = {
    kind: "page",
    key,
  };
  if (namespace) {
    const titled = await getTranslations({ locale, namespace });
    text.title = titled("title");
    text.description = titled("description");
  }
  if (key in META_TITLES) {
    const meta = await getTranslations({ locale, namespace: "meta" });
    text.metaTitle = meta(`pageTitles.${key}`);
  }
  const [space, titleKey, descriptionKey] = PAGE_TITLES[key] ?? [];
  if (space && titleKey) {
    const own = await getTranslations({ locale, namespace: space });
    text.title = own(titleKey);
    if (descriptionKey) text.description = own(descriptionKey);
  }
  const legal = LEGAL[key]?.[locale];
  if (legal) {
    text.title = legal.title;
    text.description = legal.description;
  }
  return text;
}

/**
 * Lo que leen las redes al compartir el enlace; la imagen la pone cada `opengraph-image.tsx`. `url` es la canónica
 * (absoluta): sin ella, cada red tomaba la dirección tal como se compartió, con su `utm_…`.
 */
export function openGraph(
  locale: Locale,
  title: string,
  description?: string,
  url?: string,
): NonNullable<Metadata["openGraph"]> {
  return {
    title: title === SITE_NAME ? title : `${title} | ${SITE_NAME}`,
    ...(description ? { description } : {}),
    ...(url ? { url } : {}),
    type: "website",
    siteName: SITE_NAME,
    locale: locale === "es" ? "es_ES" : "en_GB",
    alternateLocale: locale === "es" ? "en_GB" : "es_ES",
  };
}

/**
 * Metadatos de la página que no existe. Los da `not-found.tsx` y también la ruta que llama a `notFound()`: el HTML sale
 * con los de `not-found.tsx`, pero la carga de React lleva los de la ruta y, al hidratar, el título pasaba a ser el de la
 * portada (el del layout, porque la ruta no devolvía ninguno).
 */
export async function notFoundMetadata(locale: Locale): Promise<Metadata> {
  const t = await getTranslations({ locale, namespace: "notFound" });
  return { title: t("title"), description: t("text"), robots: { index: false } };
}
