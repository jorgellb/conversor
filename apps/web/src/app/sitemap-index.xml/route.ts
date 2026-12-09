// Índice de los sitemaps, servido en /sitemap.xml por la reescritura de next.config.ts, la dirección que los buscadores y Search Console prueban por defecto: con un
// sitemap por idioma (sitemap.ts, en /sitemap/es.xml y /sitemap/en.xml) aquí respondía la página 404.
import { routing } from "@/i18n/routing";
import { webUrl } from "@/lib/site";

export const dynamic = "force-dynamic";

function sitemapIndex(): string {
  const base = webUrl();
  const entries = routing.locales.map((id) => `<sitemap>\n<loc>${base}/sitemap/${id}.xml</loc>\n</sitemap>`);
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ...entries,
    "</sitemapindex>",
    "",
  ].join("\n");
}

export function GET(): Response {
  return new Response(sitemapIndex(), { headers: { "Content-Type": "application/xml; charset=utf-8" } });
}
