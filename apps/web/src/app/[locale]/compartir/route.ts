// Destino de «Compartir» con la app instalada (D-310). Lo recibe el service worker (sw.js), que guarda los archivos y
// abre convertir-archivo con ellos; esto solo responde si no lo hay (borrado o aún sin activar): los archivos no se
// pueden pasar a la página desde aquí sin subirlos, así que abre convertir-archivo diciendo que no han llegado.
import { hasLocale } from "next-intl";

import { routing } from "@/i18n/routing";
import { pagePath } from "@/lib/site";

// Relativa: tras el proxy, `request.url` lleva el host interno.
function toConverter(locale: string, query: string): Response {
  if (!hasLocale(routing.locales, locale)) return new Response(null, { status: 404 });
  return new Response(null, { status: 303, headers: { Location: `${pagePath(locale, "convertirArchivo")}${query}` } });
}

export async function POST(_request: Request, { params }: { params: Promise<{ locale: string }> }) {
  return toConverter((await params).locale, "?compartido=0");
}

export async function GET(_request: Request, { params }: { params: Promise<{ locale: string }> }) {
  return toConverter((await params).locale, "");
}
