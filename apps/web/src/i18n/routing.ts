import { defineRouting } from "next-intl/routing";

export const routing = defineRouting({
  locales: ["es", "en"],
  defaultLocale: "es",
  localePrefix: "always",
  localeDetection: true,
  // Sin la cabecera `Link` con hreflang que next-intl pone en cada respuesta: no conoce los slugs traducidos y mandaba
  // /en/unir-pdf (una redirección) y un x-default sin idioma (/unir-pdf), en contra de los hreflang del HTML, que son
  // los buenos (lib/page-metadata.ts).
  alternateLinks: false,
});

export type Locale = (typeof routing.locales)[number];
