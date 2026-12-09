// Imagen al compartir la portada (D-311); antes no tenía ninguna.
import { hasLocale } from "next-intl";

import { routing, type Locale } from "@/i18n/routing";
import { OG_SIZE, ogImage } from "@/lib/og";
import { cardFor, ogAlt } from "@/lib/og-card";

const localeOf = (raw: string): Locale => (hasLocale(routing.locales, raw) ? raw : routing.defaultLocale);

export async function generateImageMetadata({ params }: { params: { locale: string } }) {
  return [
    {
      id: "tarjeta",
      alt: ogAlt(await cardFor(localeOf(params.locale), null)),
      size: OG_SIZE,
      contentType: "image/png",
    },
  ];
}

export default async function OpenGraphImage({ params }: { params: Promise<{ locale: string }> }) {
  return ogImage(await cardFor(localeOf((await params).locale), null));
}
