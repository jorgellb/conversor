// Manifiesto de la app instalable (8.3) por idioma (D-309): antes había uno solo que arrancaba en /es y mezclaba los
// accesos directos de los dos idiomas, y su único icono era el SVG, que iOS no usa ni Android puede recortar a su forma.
import type { MetadataRoute } from "next";

import type { Locale } from "../i18n/routing";
import { disabledByEnv } from "./flags";
import { nameOf, toolBySlugEs } from "./registry";
import { SITE_NAME, toolPath } from "./site";

/** Accesos directos desde el icono instalado: el escáner (pensado para el móvil) y las dos más usadas. */
const SHORTCUTS = ["escaner-pdf", "unir-pdf", "comprimir-pdf"];

export async function buildManifest(locale: Locale): Promise<MetadataRoute.Manifest> {
  // Los textos, leídos directamente: así no depende de la petición (lo usa también /manifest.webmanifest).
  const messages = (await import(`../../messages/${locale}.json`)).default as { meta: { homeDescription: string } };
  const shortcuts = SHORTCUTS.flatMap((slug) => {
    const tool = toolBySlugEs(slug);
    if (!tool || disabledByEnv(slug)) return [];
    return [{ name: nameOf(tool, locale), url: toolPath(locale, tool), icons: [{ src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }] }];
  });
  return {
    // El mismo `id` en los dos idiomas: instalarla desde /en o desde /es es la misma app.
    id: "/",
    name: SITE_NAME,
    short_name: SITE_NAME,
    description: messages.meta.homeDescription,
    lang: locale,
    dir: "ltr",
    start_url: `/${locale}`,
    scope: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: "#c9620a",
    icons: [
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" },
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      // A sangre y con el dibujo dentro de la zona segura: Android lo recorta en círculo, gota o cuadrado.
      { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
    shortcuts,
  };
}
