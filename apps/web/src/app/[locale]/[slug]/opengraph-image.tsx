// Imagen al compartir una herramienta, una categoría o una página (8.2, D-311), con su texto alternativo.
import { hasLocale } from "next-intl";

import { routing, type Locale } from "@/i18n/routing";
import { OG_SIZE, ogImage } from "@/lib/og";
import { cardFor, ogAlt } from "@/lib/og-card";
import { pageText } from "@/lib/page-text";

const localeOf = (raw: string): Locale => (hasLocale(routing.locales, raw) ? raw : routing.defaultLocale);

export async function generateImageMetadata({ params }: { params: { locale: string; slug: string } }) {
  const locale = localeOf(params.locale);
  const card = await cardFor(locale, await pageText(locale, params.slug));
  return [{ id: "tarjeta", alt: ogAlt(card), size: OG_SIZE, contentType: "image/png" }];
}

export default async function OpenGraphImage({ params }: { params: Promise<{ locale: string; slug: string }> }) {
  const { locale: raw, slug } = await params;
  const locale = localeOf(raw);
  return ogImage(await cardFor(locale, await pageText(locale, slug)));
}
