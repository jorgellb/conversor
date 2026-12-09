// Una sola regla del pase en toda la web (D-281): lo que dicen de cada herramienta sus metadatos y su JSON-LD (la regla
// de la API) tiene que ser lo que cuentan la portada y la página de precios y lo que marcan los menús. Antes la portada y
// los precios contaban por la clase de coste y se separaron (D-342): convertir-desde-pdf, que pide el pase salvo a
// imagen, salía como gratis. Se pintan las dos páginas de verdad y se comparan sus números con los metadatos.
import { readFileSync } from "node:fs";
import path from "node:path";

import { createTranslator, NextIntlClientProvider } from "next-intl";
import { createElement, type ReactNode } from "react";
import { prerender } from "react-dom/static";
import { describe, expect, it, vi } from "vitest";

const { MESSAGES } = vi.hoisted(() => {
  const { readFileSync } = require("node:fs") as typeof import("node:fs");
  const { join } = require("node:path") as typeof import("node:path");
  const load = (locale: string) =>
    JSON.parse(readFileSync(join(import.meta.dirname, `../messages/${locale}.json`), "utf-8"));
  return { MESSAGES: { es: load("es"), en: load("en") } as Record<string, Record<string, unknown>> };
});

vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: string; namespace: string }) =>
    createTranslator({ locale, messages: MESSAGES[locale], namespace }),
  getMessages: async ({ locale }: { locale: string }) => MESSAGES[locale],
  setRequestLocale: () => {},
}));
vi.mock("next/headers", () => ({ headers: async () => new Headers() }));
// El proveedor de mensajes de las vistas deduce el idioma de la petición; aquí lo pone el de la prueba.
vi.mock("../src/components/ViewMessages", () => ({
  VIEW_NAMESPACES: [],
  ViewMessages: ({ children }: { children: ReactNode }) => children,
}));

const { default: Home } = await import("../src/app/[locale]/page");
const { PricingPage } = await import("../src/components/PricingPage");
const { toolJsonLd } = await import("../src/lib/json-ld");
const { categoryGroups } = await import("../src/lib/menu");
const { slugMetadata } = await import("../src/lib/page-metadata");
const { disabledByEnv } = await import("../src/lib/flags");
const { CATEGORIES, PLANS, TOOLS, slugOf } = await import("../src/lib/registry");
const { toolPath } = await import("../src/lib/site");

type Locale = "es" | "en";
const LOCALES: Locale[] = ["es", "en"];

// Con `children` opcional, para pasárselo a createElement como tercer argumento (esto es .ts, sin JSX).
const Provider = NextIntlClientProvider as unknown as (props: {
  locale: string;
  messages: unknown;
  timeZone: string;
  children?: ReactNode;
}) => ReactNode;

async function html(locale: Locale, node: ReactNode): Promise<string> {
  const tree = createElement(Provider, { locale, messages: MESSAGES[locale], timeZone: "Europe/Madrid" }, node);
  const { prelude } = await prerender(tree);
  return new Response(prelude).text();
}

/** Textos de un espacio de mensajes (sin los tipos de next-intl, que aquí no conocen los mensajes). */
const translator = (locale: Locale, namespace: string) =>
  createTranslator({ locale, messages: MESSAGES[locale], namespace }) as unknown as (
    key: string,
    values?: Record<string, number>,
  ) => string;

/** Como lo escribe React en el HTML. */
const escape = (text: string) =>
  text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#x27;");

/** Las que se anuncian: encendidas y sin los alias (D-55), como en la portada y los precios. */
const listed = TOOLS.filter((tool) => !tool.canonical_of && !disabledByEnv(tool.slug_es));

/** Las del pase según el JSON-LD de su página: el precio de 1 € entre sus ofertas. */
function paidByJsonLd(locale: Locale): Set<string> {
  const paid = new Set<string>();
  for (const tool of listed) {
    const [app] = toolJsonLd({ tool, locale, crumbs: [], faq: [], passName: "Pase" }) as { offers?: unknown }[];
    const prices = [app.offers].flat().map((offer) => (offer as { price: string }).price);
    if (prices.includes("1.00")) paid.add(tool.slug_es);
  }
  return paid;
}

describe("la regla del pase es la misma en metadatos, portada, precios y menús (D-281)", () => {
  for (const locale of LOCALES) {
    const paid = paidByJsonLd(locale);
    const free = listed.length - paid.size;

    it(`${locale}: el título y la descripción de cada herramienta dicen lo mismo que su JSON-LD`, async () => {
      for (const tool of listed) {
        const meta = await slugMetadata(locale, slugOf(tool, locale), {});
        const title = String(meta.title);
        const description = String(meta.description);
        if (paid.has(tool.slug_es)) expect(title, tool.slug_es).not.toMatch(/gratis|for free/i);
        else expect(description, tool.slug_es).not.toMatch(/1 €|€1/);
      }
      // La que pide el pase salvo con algunas opciones cuenta como del pase (también en su página: «freeAPaid»).
      expect(paid.has("convertir-desde-pdf")).toBe(true);
      expect(paid.has("unir-pdf")).toBe(false);
      expect(paid.has("comprimir-video")).toBe(true);
    });

    it(`${locale}: la portada cuenta las mismas gratis y del pase`, async () => {
      const page = await html(locale, await Home({ params: Promise.resolve({ locale }) }));
      const t = translator(locale, "home");
      expect(page).toContain(`<dt>${escape(t("statTools"))}</dt><dd>${listed.length}</dd>`);
      expect(page).toContain(`<dt>${escape(t("statFree"))}</dt><dd>${free}</dd>`);
      expect(page).toContain(escape(t("pricingText", { free, paid: paid.size })));
    });

    it(`${locale}: la página de precios cuenta y enumera las mismas`, async () => {
      const page = await html(locale, await PricingPage({ locale, plans: PLANS }));
      const t = translator(locale, "pricing");
      expect(page).toContain(escape(t("freeTools", { n: free })));
      expect(page).toContain(escape(t("passTools", { n: paid.size })));
      // La lista «qué herramientas lo necesitan», por categorías: exactamente las del pase.
      const section = page.slice(
        page.indexOf('aria-labelledby="incluidas"'),
        page.indexOf('aria-labelledby="preguntas"'),
      );
      const toolHref = new Map(listed.map((tool) => [toolPath(locale, tool), tool.slug_es]));
      const shown = [...section.matchAll(/href="([^"]+)"/g)].map((m) => toolHref.get(m[1])).filter(Boolean);
      expect(new Set(shown)).toEqual(paid);
      expect(shown).toHaveLength(paid.size);
    });

    it(`${locale}: el distintivo del pase en los menús y apartados marca las mismas`, () => {
      const tools = CATEGORIES.flatMap((category) => categoryGroups(category.id, locale).flatMap((g) => g.tools));
      expect(tools.length).toBeGreaterThan(0);
      for (const tool of tools) expect(tool.paid, tool.slug).toBe(paid.has(tool.slug));
    });
  }

  it("ninguna página vuelve a contar el pase por su cuenta (con la clase de coste o el vídeo)", () => {
    for (const file of ["../src/app/[locale]/page.tsx", "../src/components/PricingPage.tsx", "../src/lib/menu.ts"]) {
      const source = readFileSync(path.join(import.meta.dirname, file), "utf-8");
      expect(source, file).not.toMatch(/cost_class|needs_video/);
      expect(source, file).toContain("usesPass");
    }
  });
});
