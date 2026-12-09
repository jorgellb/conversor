import type { Metadata } from "next";
import { notFound } from "next/navigation";

import type { Locale } from "@/i18n/routing";
import { notFoundMetadata } from "@/lib/page-text";

// Sin esto, al hidratar, el título pasaba al de la portada (ver notFoundMetadata).
export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }): Promise<Metadata> {
  return notFoundMetadata((await params).locale as Locale);
}

// Rutas de más de un tramo (/es/pdf/a/word): la página de «no encontrada» del idioma, con su cabecera, su pie y sus
// propuestas, en vez de la de fuera de /es y /en, que no tiene nada (D-301).
export default function NestedNotFound(): never {
  notFound();
}
