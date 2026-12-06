// Herramientas del buscador de la cabecera (D-312): se piden al abrirlo, no van en cada página. Como el submenú, las
// apagadas por entorno se leen al arrancar.
import { hasLocale } from "next-intl";

import { routing } from "@/i18n/routing";
import { searchIndex } from "@/lib/search-index";

export const dynamic = "force-dynamic";

export async function GET(_req: Request, { params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return new Response("Not found", { status: 404 });
  return Response.json(searchIndex(locale), {
    headers: { "Cache-Control": "public, max-age=600, stale-while-revalidate=86400" },
  });
}
