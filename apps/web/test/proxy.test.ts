// Redirecciones del proxy (D-342 d): barra final, mayúsculas y slug del otro idioma en un solo 308, con la consulta tal
// cual; lo que no es una página (tokens, rutas de más de un tramo) no cambia, y las páginas siguen con su CSP con nonce.
import { readFileSync } from "node:fs";
import path from "node:path";

import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import { canonicalPath } from "../src/lib/canonical-path";
import proxy, { config } from "../src/proxy";

const BASE = "http://localhost:3000";

function run(url: string) {
  const response = proxy(new NextRequest(new URL(url, BASE), { headers: { "accept-language": "es" } }));
  const location = response.headers.get("location");
  return { status: response.status, location: location && new URL(location).href.slice(BASE.length), response };
}

describe("redirecciones del proxy en un salto", () => {
  it.each([
    // Barra final + slug del otro idioma: antes, dos 308 (/en/unir-pdf y luego /en/merge-pdf).
    ["/en/unir-pdf/", "/en/merge-pdf"],
    ["/en/unir-pdf", "/en/merge-pdf"],
    ["/es/merge-pdf/", "/es/unir-pdf"],
    ["/es/unir-pdf/", "/es/unir-pdf"],
    ["/es/unir-pdf//", "/es/unir-pdf"],
    ["/es/", "/es"],
    // Mayúsculas: antes, 404 (o un 307 de next-intl si solo era el idioma).
    ["/es/Unir-PDF", "/es/unir-pdf"],
    ["/ES/Unir-PDF/", "/es/unir-pdf"],
    ["/en/Merge-PDF", "/en/merge-pdf"],
    ["/en/UNIR-PDF", "/en/merge-pdf"],
    ["/es/Precios", "/es/precios"],
    ["/EN/pricing", "/en/pricing"],
    ["/es/Herramientas-PDF", "/es/herramientas-pdf"],
    ["/ES", "/es"],
    // «Redactar PDF» pasó a llamarse «Censurar PDF»: su dirección de antes, en los dos idiomas.
    ["/es/redactar-pdf", "/es/censurar-pdf"],
    ["/ES/Redactar-PDF/", "/es/censurar-pdf"],
    ["/es/redact-pdf", "/es/censurar-pdf"],
    ["/en/redactar-pdf", "/en/redact-pdf"],
    ["/en/censurar-pdf", "/en/redact-pdf"],
    // Sin idioma: solo la barra; el idioma lo elige después next-intl, como antes.
    ["/unir-pdf/", "/unir-pdf"],
  ])("%s → 308 %s", (from, to) => {
    const { status, location } = run(from);
    expect(status).toBe(308);
    expect(location).toBe(to);
  });

  it("conserva la consulta tal cual, con sus mayúsculas", () => {
    expect(run("/en/Unir-PDF/?Origen=Correo&b=XyZ")).toMatchObject({
      status: 308,
      location: "/en/merge-pdf?Origen=Correo&b=XyZ",
    });
    expect(run("/es/convertir-archivo/?de=BMP&a=ico").location).toBe("/es/convertir-archivo?de=BMP&a=ico");
  });

  it("no toca lo que no es una página: tokens, rutas de más de un tramo ni sus mayúsculas", () => {
    for (const url of [
      "/es/AbCdEf123",
      "/es/nueva-contrasena?token=AbC.DeF",
      "/es/firmar-documento",
      "/es/cuenta/Compras",
      "/es/unir-pdf/AbC",
      "/es/compartir",
      "/Unir-PDF",
    ])
      expect(canonicalPath(new URL(url, BASE).pathname), url).toBeNull();
    // La consulta de una página canónica llega a la página sin redirección.
    const { status, location } = run("/es/nueva-contrasena?token=AbC.DeF");
    expect(location).toBeNull();
    expect(status).toBe(200);
  });

  it("las páginas siguen con la CSP con nonce, en la respuesta y en la petición que lee Next", () => {
    const { status, location, response } = run("/es/unir-pdf");
    expect(status).toBe(200);
    expect(location).toBeNull();
    const csp = response.headers.get("content-security-policy");
    expect(csp).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+'/);
    expect(response.headers.get("x-middleware-request-x-nonce")).toBe(csp!.match(/'nonce-([^']+)'/)![1]);
  });

  it("la barra final la quita el proxy, no Next (si no, serían dos saltos), y el proxy ve las páginas con barra", async () => {
    const nextConfig = readFileSync(path.join(import.meta.dirname, "../next.config.ts"), "utf-8");
    expect(nextConfig).toMatch(/skipTrailingSlashRedirect: true/);
    // El matcher, compilado como lo compila Next (módulo interno: sus tipos no exportan getMiddlewareMatchers).
    const { getMiddlewareMatchers } = (await import("next/dist/build/analysis/get-page-static-info.js")) as unknown as {
      getMiddlewareMatchers: (matchers: string[], nextConfig: object) => { regexp: string }[];
    };
    const matchers = getMiddlewareMatchers(config.matcher, {}).map((m) => new RegExp(m.regexp));
    const matches = (url: string) => matchers.some((re) => re.test(url));
    for (const url of ["/en/unir-pdf/", "/es/", "/es/Unir-PDF", "/ES"]) expect(matches(url), url).toBe(true);
    for (const url of ["/api/auth/get-session", "/_next/static/a.js", "/icon.svg"])
      expect(matches(url), url).toBe(false);
  });
});
