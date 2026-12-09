// Qué dice la imagen al compartir cada página (D-311): lo mismo que su título y descripción (lib/page-text.ts), con la
// categoría en su color y, en las herramientas, si el archivo sale o no del dispositivo, como en la propia página.
import { getTranslations } from "next-intl/server";

import type { Locale } from "@/i18n/routing";
import { CATEGORY_COLORS, type OgCard } from "./og";
import type { PageText } from "./page-text";
import { CATEGORIES, PLANS } from "./registry";
import { SITE_NAME } from "./site";

function eyebrow(locale: Locale, id: string): OgCard["eyebrow"] {
  const category = CATEGORIES.find((c) => c.id === id);
  return category ? { text: category[locale], color: CATEGORY_COLORS[id] ?? CATEGORY_COLORS.convert } : undefined;
}

/** La de la portada para la portada y para lo que no tenga texto propio. */
export async function cardFor(locale: Locale, text: PageText | null): Promise<OgCard> {
  const home = await getTranslations({ locale, namespace: "home" });
  const free = { text: home("trustFree") };
  if (!text?.title) {
    const meta = await getTranslations({ locale, namespace: "meta" });
    return { site: SITE_NAME, title: meta("homeTitle"), description: meta("homeDescription"), note: free };
  }
  if (text.kind === "tool") {
    const t = await getTranslations({ locale, namespace: "tool" });
    const note =
      text.tool.where === "client"
        ? { text: t("clientNotice"), ok: true }
        : { text: t("serverNotice", { hours: Number(PLANS.anon.retention_hours) }) };
    return {
      site: SITE_NAME,
      title: text.title,
      description: text.description,
      eyebrow: eyebrow(locale, text.tool.category),
      note,
    };
  }
  if (text.kind === "category") {
    return {
      site: SITE_NAME,
      title: text.title,
      description: text.description,
      eyebrow: eyebrow(locale, text.category),
      note: free,
    };
  }
  return { site: SITE_NAME, title: text.title, description: text.description, note: free };
}

/** Texto alternativo de la imagen (`og:image:alt`): lo que dice. */
export function ogAlt(card: OgCard): string {
  return [card.title, card.description, card.site].filter(Boolean).join(" · ");
}
