// Idioma (next-intl) y cabeceras por petición (12.4): CSP con nonce y dominios de terceros solo donde hacen falta.
import createMiddleware from "next-intl/middleware";
import { NextResponse, type NextRequest } from "next/server";

import { routing } from "./i18n/routing";
import { canonicalPath } from "./lib/canonical-path";
import { buildCsp } from "./lib/csp";

const handleI18nRouting = createMiddleware(routing);

export default function proxy(request: NextRequest) {
  // Barra final, mayúsculas y slug del otro idioma, en un solo 308 y con la consulta tal cual (D-342). Antes de nada:
  // la redirección no lleva página, ni nonce.
  const canonical = canonicalPath(request.nextUrl.pathname);
  if (canonical) {
    // Con URL y no con nextUrl.clone(), que vuelve a poner la barra final si la dirección la llevaba. Next la deja
    // relativa al responder.
    const url = new URL(request.url);
    url.pathname = canonical;
    return NextResponse.redirect(url, 308);
  }
  const nonce = btoa(crypto.randomUUID());
  const csp = buildCsp(nonce, request.nextUrl.pathname);
  // Next.js toma el nonce de la cabecera CSP de la petición; next-intl copia estas cabeceras al reescribir.
  request.headers.set("content-security-policy", csp);
  request.headers.set("x-nonce", nonce);
  // La página de «no encontrada» no recibe la ruta: la lee de aquí para proponer herramientas parecidas (D-301).
  request.headers.set("x-pathname", request.nextUrl.pathname);
  const response = handleI18nRouting(request);
  response.headers.set("Content-Security-Policy", csp);
  return response;
}

export const config = {
  matcher: ["/((?!api|_next|_vercel|.*\\..*).*)"],
};
