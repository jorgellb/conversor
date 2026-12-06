import type { MetadataRoute } from "next";

import { buildManifest } from "@/lib/manifest";

// /manifest.webmanifest, el que enlazaban las páginas hasta D-309: queda en español (el idioma por defecto) para las
// copias guardadas que aún lo piden; las páginas enlazan ahora el de su idioma.
export const dynamic = "force-dynamic";

export default function manifest(): Promise<MetadataRoute.Manifest> {
  return buildManifest("es");
}
