// Título y descripción de cada página de /[locale]/[slug]: los usan sus metadatos y la imagen que sale al compartir el
// enlace (D-311), para que digan lo mismo.
import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { LEGAL } from "@/components/legal";
import type { Locale } from "@/i18n/routing";
import { findTool, nameOf, summaryOf, type ToolSpec } from "./registry";
import { categoryOfSlug, SITE_NAME, staticKeyOf, type StaticKey } from "./site";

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

export type PageText =
  | { kind: "tool"; tool: ToolSpec; title: string; description: string }
  | { kind: "category"; category: string; title: string; description: string }
  | { kind: "page"; key: StaticKey; title?: string; description?: string };

export async function pageText(locale: Locale, slug: string): Promise<PageText | null> {
  const tool = findTool(slug, locale);
  if (tool) return { kind: "tool", tool, title: nameOf(tool, locale), description: summaryOf(tool, locale) };
  const category = categoryOfSlug(slug, locale);
  if (category) {
    const tc = await getTranslations({ locale, namespace: "categoryPage" });
    return { kind: "category", category, title: tc(`titles.${category}`), description: tc(`descriptions.${category}`) };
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
  const text: { kind: "page"; key: StaticKey; title?: string; description?: string } = { kind: "page", key };
  if (namespace) {
    const titled = await getTranslations({ locale, namespace });
    text.title = titled("title");
    text.description = titled("description");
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

/** Lo que leen las redes al compartir el enlace; la imagen la pone cada `opengraph-image.tsx`. */
export function openGraph(locale: Locale, title: string, description?: string): NonNullable<Metadata["openGraph"]> {
  return {
    title: title === SITE_NAME ? title : `${title} | ${SITE_NAME}`,
    ...(description ? { description } : {}),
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
