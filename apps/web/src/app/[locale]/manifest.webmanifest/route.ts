// /es/manifest.webmanifest y /en/manifest.webmanifest (D-309): cada idioma enlaza el suyo desde la plantilla.
import { hasLocale } from "next-intl";

import { routing } from "@/i18n/routing";
import { buildManifest } from "@/lib/manifest";

// En cada petición, no al construir: los accesos directos y los tipos que abre siguen a las herramientas encendidas en
// el despliegue (TOOL_<SLUG>_ENABLED se lee al arrancar, no al construir la imagen).
export const dynamic = "force-dynamic";

export async function GET(_request: Request, { params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) return new Response(null, { status: 404 });
  return Response.json(await buildManifest(locale), { headers: { "Content-Type": "application/manifest+json" } });
}
