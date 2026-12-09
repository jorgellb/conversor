import type { MetadataRoute } from "next";

import { webUrl } from "@/lib/site";

export const dynamic = "force-dynamic";

/**
 * Solo lo que no es una página. La cuenta, la administración, entrar, el pago… llevan `noindex` (lib/page-metadata.ts):
 * si se cerraran aquí, el buscador no leería esa etiqueta y podría listar la URL sin contenido si alguien la enlaza
 * (D-342). Las descargas, los resultados compartidos y las solicitudes de firma van en otro dominio (infra/caddy).
 */
const DISALLOW = ["/api/"];

export default function robots(): MetadataRoute.Robots {
  const base = webUrl();
  const indexable = process.env.APP_ENV === "production" && process.env.SITE_INDEXABLE !== "false";
  return {
    rules: indexable ? [{ userAgent: "*", allow: "/", disallow: DISALLOW }] : [{ userAgent: "*", disallow: "/" }],
    sitemap: [`${base}/sitemap/es.xml`, `${base}/sitemap/en.xml`],
  };
}
