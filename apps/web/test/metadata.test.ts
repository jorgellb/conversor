import { readFileSync } from "node:fs";
import path from "node:path";

import type { Metadata } from "next";
import { createTranslator } from "next-intl";
import { describe, expect, it, vi } from "vitest";

// Las páginas con texto propio toman el título y la descripción de su espacio de mensajes (lib/page-text.ts, D-311):
// si falta la clave, next-intl lo registra como MISSING_MESSAGE en cada visita y la página sale sin descripción (D-267).
const PAGE = readFileSync(path.join(import.meta.dirname, "../src/lib/page-text.ts"), "utf-8");
// La expresión de `namespace` ocupa varias líneas desde que el código pasa por oxfmt (D-322): hasta el primer `;`.
const start = PAGE.indexOf("const namespace =");
const expr = PAGE.slice(start, PAGE.indexOf(";", start));
const namespaces = [...expr.matchAll(/\?\s+"([a-zA-Z]+)"/g)].map((m) => m[1]);

describe("metadatos de las páginas con texto propio", () => {
  it("encuentra los espacios de mensajes de la página", () => {
    expect(namespaces).toEqual(expect.arrayContaining(["createPdf", "converter", "fileConverter", "signerPage"]));
  });

  for (const locale of ["es", "en"]) {
    const messages = JSON.parse(readFileSync(path.join(import.meta.dirname, `../messages/${locale}.json`), "utf-8"));
    it.each(namespaces)(`${locale}: %s tiene título y descripción`, (ns) => {
      expect(typeof messages[ns]?.title).toBe("string");
      expect(messages[ns]?.description?.length).toBeGreaterThan(40);
    });
  }
});

// ——— Metadatos de todas las páginas, como los da Next (lib/page-metadata.ts) ———

const { BASE, MESSAGES, REVIEWED } = await vi.hoisted(async () => {
  const BASE = "https://conversor.example";
  process.env.PUBLIC_WEB_URL = BASE;
  const { readFileSync } = await import("node:fs");
  const { join } = await import("node:path");
  const load = (locale: string) =>
    JSON.parse(readFileSync(join(import.meta.dirname, `../messages/${locale}.json`), "utf-8"));
  // Contenido revisado (7.22) solo para estas: hoy no hay ninguna, y así se prueban el sitemap y los hreflang de las
  // herramientas indexables, también la que solo se indexa en un idioma (comprimir-pdf), el alias pub-a-pdf (D-55) y la
  // que en español no está en su identificador (redactar-pdf, en /es/censurar-pdf).
  const REVIEWED = new Set([
    "es:unir-pdf",
    "en:unir-pdf",
    "es:comprimir-pdf",
    "es:publisher-a-pdf",
    "en:publisher-a-pdf",
    "es:redactar-pdf",
    "en:redactar-pdf",
  ]);
  return { BASE, MESSAGES: { es: load("es"), en: load("en") } as Record<string, Record<string, unknown>>, REVIEWED };
});

vi.mock("next-intl/server", () => ({
  getTranslations: async ({ locale, namespace }: { locale: string; namespace: string }) =>
    createTranslator({ locale, messages: MESSAGES[locale], namespace }),
}));

vi.mock("../src/lib/content", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/lib/content")>()),
  contentReady: (locale: string, slug: string) => REVIEWED.has(`${locale}:${slug}`),
}));

const { routing } = await import("../src/i18n/routing");
const { homeMetadata, slugMetadata, toolIndexable } = await import("../src/lib/page-metadata");
const { pageText, TITLE_MAX, DESCRIPTION_MAX } = await import("../src/lib/page-text");
const { homeJsonLd, jsonLdHtml, toolJsonLd } = await import("../src/lib/json-ld");
const { passPricing } = await import("../src/lib/pass");
const { clientSpec, nameOf, slugOf, summaryOf, TOOLS, toolBySlugEs } = await import("../src/lib/registry");
const { toolContent } = await import("../src/lib/content");
const site = await import("../src/lib/site");
const { CATEGORY_PAGES, PRIVATE_PAGES, SITE_NAME, STATIC_PAGES } = site;
const sitemap = (await import("../src/app/sitemap")).default;
const robots = (await import("../src/app/robots")).default;
const { GET: sitemapIndex } = await import("../src/app/sitemap-index.xml/route");

type Locale = "es" | "en";
type StaticKey = keyof typeof STATIC_PAGES;
type Page = { locale: Locale; path: string; kind: "home" | "tool" | "category" | "page"; key?: string; meta: Metadata };

const LOCALES: Locale[] = ["es", "en"];
/** Páginas de servicio, con un título corto a propósito («Ayuda», «Aviso legal»): se buscan por la marca. */
const SHORT_TITLE: StaticKey[] = ["ayuda", "contacto", "privacidad", "terminos", "avisoLegal"];
/** Textos legales (components/legal.ts): su descripción es la entradilla de la página y la revisa un profesional. */
const SHORT_DESCRIPTION: StaticKey[] = ["privacidad", "terminos", "avisoLegal"];

async function allPages(): Promise<Page[]> {
  const pages: Page[] = [];
  for (const locale of LOCALES) {
    pages.push({ locale, path: `/${locale}`, kind: "home", meta: await homeMetadata(locale) });
    for (const tool of TOOLS) {
      const slug = slugOf(tool, locale);
      pages.push({
        locale,
        path: `/${locale}/${slug}`,
        kind: "tool",
        key: tool.slug_es,
        meta: await slugMetadata(locale, slug, {}),
      });
    }
    for (const id of Object.keys(CATEGORY_PAGES)) {
      const slug = CATEGORY_PAGES[id][locale];
      pages.push({
        locale,
        path: `/${locale}/${slug}`,
        kind: "category",
        key: id,
        meta: await slugMetadata(locale, slug, {}),
      });
    }
    for (const key of Object.keys(STATIC_PAGES) as StaticKey[]) {
      const slug = STATIC_PAGES[key][locale];
      pages.push({ locale, path: `/${locale}/${slug}`, kind: "page", key, meta: await slugMetadata(locale, slug, {}) });
    }
  }
  return pages;
}

const PAGES = await allPages();
const byPath = new Map(PAGES.map((p) => [p.path, p]));
const isPrivate = (p: Page) => p.kind === "page" && PRIVATE_PAGES.includes(p.key as StaticKey);
const isAlias = (p: Page) => p.kind === "tool" && Boolean(toolBySlugEs(p.key!)?.canonical_of);
const noindex = (p: Page) => {
  const robots = p.meta.robots as { index?: boolean } | undefined;
  return robots?.index === false;
};
/** El `<title>` tal como sale: el de la portada lo pone el layout; el resto pasa por la plantilla «%s | marca». */
const fullTitle = (p: Page) =>
  p.kind === "home"
    ? `${MESSAGES[p.locale].meta && (MESSAGES[p.locale].meta as Record<string, string>).homeTitle} | ${SITE_NAME}`
    : `${p.meta.title as string} | ${SITE_NAME}`;
const description = (p: Page) =>
  p.kind === "home"
    ? (MESSAGES[p.locale].meta as Record<string, string>).homeDescription
    : (p.meta.description as string);
const links = (p: Page) => p.meta.alternates as { canonical?: string; languages?: Record<string, string> } | undefined;

describe("título y descripción de cada página para el buscador", () => {
  const visible = PAGES.filter((p) => !isPrivate(p));

  it("cubre la portada, las herramientas, los apartados y las páginas fijas en los dos idiomas", () => {
    expect(PAGES.length).toBe(
      2 * (1 + TOOLS.length + Object.keys(CATEGORY_PAGES).length + Object.keys(STATIC_PAGES).length),
    );
  });

  it("el título cabe en un resultado de búsqueda y lleva la marca una sola vez", () => {
    const bad = visible
      .map((p) => [p.path, fullTitle(p)] as const)
      .filter(([, title]) => title.length > TITLE_MAX || title.split(SITE_NAME).length !== 2);
    expect(bad).toEqual([]);
    const short = visible
      .filter((p) => !SHORT_TITLE.includes(p.key as StaticKey))
      .map((p) => [p.path, fullTitle(p)] as const)
      .filter(([, title]) => title.length < 30);
    expect(short).toEqual([]);
  });

  it("la descripción tiene la longitud que enseña un resultado de búsqueda", () => {
    const bad = visible
      .filter((p) => !SHORT_DESCRIPTION.includes(p.key as StaticKey))
      .map((p) => [p.path, description(p)?.length ?? 0] as const)
      .filter(([, length]) => length < 90 || length > DESCRIPTION_MAX + 10);
    expect(bad).toEqual([]);
  });

  it("títulos y descripciones no se repiten entre páginas del mismo idioma", () => {
    for (const locale of LOCALES) {
      const pages = visible.filter((p) => p.locale === locale && !isAlias(p));
      const dupes = (values: string[]) => values.filter((v, i) => values.indexOf(v) !== i);
      expect(dupes(pages.map(fullTitle)), locale).toEqual([]);
      expect(dupes(pages.map(description)), locale).toEqual([]);
    }
  });

  it("están en el idioma de la página", () => {
    // Palabras que solo salen en el otro idioma: un texto sin traducir o un mensaje que cae al del otro idioma.
    const spanish = /\b(de|del|para|con|sin|los|las|una|archivo|gratis|tu)\b/i;
    const english = /\b(the|and|with|your|free|file|without|to)\b/i;
    const bad = visible
      .filter((p) => (p.locale === "en" ? spanish : english).test(`${fullTitle(p)} ${description(p)}`))
      .map((p) => `${p.path}: ${fullTitle(p)} · ${description(p)}`);
    expect(bad).toEqual([]);
  });

  it("el título del buscador empieza por el nombre de la herramienta, que es su h1", () => {
    for (const p of PAGES.filter((x) => x.kind === "tool")) {
      const tool = toolBySlugEs(p.key!)!;
      expect((p.meta.title as string).startsWith(nameOf(tool, p.locale)), p.path).toBe(true);
    }
  });

  it("el título de cada apartado lleva su h1", async () => {
    for (const p of PAGES.filter((x) => x.kind === "category")) {
      const h1 = (await pageText(p.locale, CATEGORY_PAGES[p.key!][p.locale]))?.title ?? "";
      expect(h1.length).toBeGreaterThan(0);
      // «Firma electrónica: …», «Online PDF tools: …» (el h1 es «PDF tools»): el h1 está en el título.
      expect((p.meta.title as string).toLowerCase(), p.path).toContain(h1.toLowerCase());
    }
  });

  it("dice gratis solo de lo que es gratis y el pase solo de lo que lo pide (D-273, D-281)", () => {
    for (const p of PAGES.filter((x) => x.kind === "tool")) {
      const pricing = passPricing(clientSpec(toolBySlugEs(p.key!)!, p.locale));
      const title = p.meta.title as string;
      // Al resumen se le añade lo que cuesta si cabe en 160 caracteres; si no, va el resumen solo.
      const summary = summaryOf(toolBySlugEs(p.key!)!, p.locale).trim();
      const added = description(p).slice(summary.length).replace(/^\./, "").trim();
      expect(description(p).startsWith(summary), p.path).toBe(true);
      if (pricing !== "free") expect(title, p.path).not.toMatch(/gratis|free\b/i);
      if (pricing === "pass") expect(added, p.path).not.toMatch(/gratis|free\b/i);
      // Las que son gratis o de pago según las opciones lo dicen así.
      if (pricing !== "free" && added) expect(added, p.path).toMatch(/1 €|€1/);
      if (pricing === "free") expect(description(p), p.path).not.toMatch(/1 €|€1/);
    }
  });
});

describe("canonical, hreflang y redes", () => {
  it("canonical absoluta a la propia página (un alias, a su herramienta: D-55)", () => {
    for (const p of PAGES.filter((x) => !isPrivate(x))) {
      const canonical = links(p)?.canonical;
      if (isAlias(p)) {
        const target = toolBySlugEs(toolBySlugEs(p.key!)!.canonical_of!)!;
        expect(canonical, p.path).toBe(`${BASE}/${p.locale}/${slugOf(target, p.locale)}`);
      } else expect(canonical, p.path).toBe(`${BASE}${p.path}`);
    }
  });

  it("hreflang es, en y x-default con el slug de cada idioma, y recíprocos", () => {
    for (const p of PAGES.filter((x) => !isPrivate(x) && !isAlias(x))) {
      const languages = links(p)?.languages ?? {};
      const own = links(p)!.canonical!;
      expect(languages[p.locale], p.path).toBe(own);
      expect(languages["x-default"], p.path).toBeTruthy();
      for (const [lang, href] of Object.entries(languages)) {
        expect(href.startsWith(`${BASE}/`), `${p.path} ${lang}`).toBe(true);
        const target = byPath.get(href.slice(BASE.length));
        // Apunta a una página que existe (no a una redirección como /en/unir-pdf), y si se indexa, esa vuelve a esta.
        expect(target, `${p.path} → ${href}`).toBeDefined();
        if (lang !== "x-default" && !noindex(p))
          expect(links(target!)?.languages?.[p.locale], `${href} → ${p.path}`).toBe(own);
      }
      if (!noindex(p)) {
        // Indexable: los hreflang solo llevan a versiones que también se indexan.
        for (const href of Object.values(languages))
          expect(noindex(byPath.get(href.slice(BASE.length))!), href).toBe(false);
      } else expect(Object.keys(languages).sort(), p.path).toEqual(["en", "es", "x-default"]);
    }
    // La que solo se indexa en español no anuncia la versión inglesa (con noindex).
    expect(links(byPath.get("/es/comprimir-pdf")!)?.languages).toEqual({
      es: `${BASE}/es/comprimir-pdf`,
      "x-default": `${BASE}/es/comprimir-pdf`,
    });
    expect(links(byPath.get("/en/merge-pdf")!)?.languages).toEqual({
      es: `${BASE}/es/unir-pdf`,
      en: `${BASE}/en/merge-pdf`,
      "x-default": `${BASE}/es/unir-pdf`,
    });
  });

  it("Open Graph con la URL canónica, el idioma y el otro idioma", () => {
    for (const p of PAGES.filter((x) => !isPrivate(x))) {
      const og = p.meta.openGraph as Record<string, unknown>;
      expect(og?.url, p.path).toBe(links(p)!.canonical);
      expect(og.locale, p.path).toBe(p.locale === "es" ? "es_ES" : "en_GB");
      expect(og.alternateLocale, p.path).toBe(p.locale === "es" ? "en_GB" : "es_ES");
      expect(og.title, p.path).toBe(fullTitle(p));
      expect(og.description, p.path).toBe(description(p));
    }
  });

  it("las páginas privadas ni se indexan ni se siguen, y no llevan canonical ni hreflang", () => {
    const privates = PAGES.filter(isPrivate);
    expect(privates.length).toBe(2 * PRIVATE_PAGES.length);
    for (const p of privates) {
      expect(p.meta.robots, p.path).toEqual({ index: false, follow: false });
      expect(p.meta.alternates, p.path).toBeUndefined();
    }
  });

  it("una herramienta sin contenido revisado lleva noindex, follow; con él, se indexa (7.22)", () => {
    for (const p of PAGES.filter((x) => x.kind === "tool")) {
      const tool = toolBySlugEs(p.key!)!;
      expect(noindex(p), p.path).toBe(!toolIndexable(tool, p.locale));
      if (noindex(p)) expect(p.meta.robots, p.path).toEqual({ index: false, follow: true });
    }
    expect(noindex(byPath.get("/es/unir-pdf")!)).toBe(false);
    expect(noindex(byPath.get("/en/compress-pdf")!)).toBe(true);
    // El alias sigue a su herramienta: noindex con canonical a otra serían señales contrarias.
    expect(noindex(byPath.get("/es/pub-a-pdf")!)).toBe(false);
  });

  it("un enlace del conversor con una conversión lleva noindex y ni canonical ni hreflang (D-117)", async () => {
    const shared = await slugMetadata("es", "convertir-archivo", { de: "png", a: "jpg" });
    expect(shared.robots).toEqual({ index: false, follow: true });
    expect(shared.alternates).toBeUndefined();
    const tracked = await slugMetadata("es", "convertir-archivo", { utm_source: "x" });
    expect(tracked.robots).toBeUndefined();
    expect((tracked.alternates as { canonical: string }).canonical).toBe(`${BASE}/es/convertir-archivo`);
  });

  it("«Censurar PDF» (redactar-pdf) sale siempre con su dirección nueva, y en inglés, con la de siempre", async () => {
    const [es, en] = [`${BASE}/es/censurar-pdf`, `${BASE}/en/redact-pdf`];
    const page = byPath.get("/es/censurar-pdf")!;
    expect(page.meta.alternates).toEqual({ canonical: es, languages: { es, en, "x-default": es } });
    expect(byPath.get("/en/redact-pdf")!.meta.alternates).toEqual({
      canonical: en,
      languages: { es, en, "x-default": es },
    });
    expect(page.meta.openGraph).toMatchObject({ url: es });
    expect(page.meta.title).toMatch(/^Censurar PDF/);
    const tool = toolBySlugEs("redactar-pdf")!;
    const everything = JSON.stringify([
      PAGES.map((p) => p.meta),
      await sitemap({ id: Promise.resolve("es") }),
      await sitemap({ id: Promise.resolve("en") }),
      toolJsonLd({ tool, locale: "es", crumbs: [], faq: toolContent("es", "redactar-pdf")!.faq, passName: "Pase" }),
    ]);
    expect(everything).toContain(`"${es}"`);
    expect(everything).not.toMatch(/\/redactar-pdf|Redactar/);
  });

  it("next-intl no añade la cabecera Link con hreflang, que no conoce los slugs traducidos", () => {
    expect((routing as { alternateLinks?: boolean }).alternateLinks).toBe(false);
  });
});

describe("sitemap y robots", () => {
  it("el sitemap lleva justo las páginas indexables, con su canonical y sus mismos hreflang", async () => {
    for (const locale of LOCALES) {
      const entries = await sitemap({ id: Promise.resolve(locale) });
      const urls = entries.map((e) => e.url);
      expect(new Set(urls).size, locale).toBe(urls.length);
      for (const entry of entries) {
        const p = byPath.get(entry.url.slice(BASE.length));
        expect(p, entry.url).toBeDefined();
        expect(noindex(p!), entry.url).toBe(false);
        expect(isPrivate(p!) || isAlias(p!), entry.url).toBe(false);
        expect(links(p!)?.canonical, entry.url).toBe(entry.url);
        expect(entry.alternates?.languages, entry.url).toEqual(links(p!)?.languages);
        expect(entry.lastModified, entry.url).toBeUndefined();
      }
      const indexable = PAGES.filter(
        (p) =>
          p.locale === locale &&
          !isPrivate(p) &&
          !isAlias(p) &&
          !noindex(p) &&
          links(p)?.canonical === `${BASE}${p.path}`,
      ).map((p) => `${BASE}${p.path}`);
      expect([...urls].sort(), locale).toEqual([...indexable].sort());
    }
    // Ni cuenta, ni pago, ni administración, ni el firmante, ni la API.
    const all = [
      ...(await sitemap({ id: Promise.resolve("es") })),
      ...(await sitemap({ id: Promise.resolve("en") })),
    ].map((e) => e.url);
    for (const bad of [/\/api\//, /\/(cuenta|account|admin|pase|pass|firmar-documento|sign-document|entrar|sign-in)$/])
      expect(all.filter((u) => bad.test(u))).toEqual([]);
  });

  it("/sitemap.xml es el índice de los dos sitemaps", async () => {
    const res = sitemapIndex();
    expect(res.headers.get("content-type")).toMatch(/xml/);
    const xml = await res.text();
    expect(xml).toContain("<sitemapindex");
    expect([...xml.matchAll(/<loc>(.*?)<\/loc>/g)].map((m) => m[1])).toEqual([
      `${BASE}/sitemap/es.xml`,
      `${BASE}/sitemap/en.xml`,
    ]);
  });

  it("robots.txt deja rastrear en producción, salvo la API (también lo que lleva noindex), y lo cierra todo fuera de ella", () => {
    const env = { ...process.env };
    try {
      process.env.APP_ENV = "production";
      delete process.env.SITE_INDEXABLE;
      const prod = robots();
      const rule = [prod.rules].flat()[0];
      expect(rule.allow).toBe("/");
      expect(rule.disallow).toEqual(["/api/"]);
      // Una página con noindex tiene que poder rastrearse para que el buscador lo lea: si robots.txt la cierra, puede
      // listar la URL sin contenido cuando alguien la enlaza (D-342). Tampoco sus subrutas (/es/cuenta/x da 404).
      const blocked = (url: string) => [rule.disallow ?? []].flat().some((prefix) => url.startsWith(prefix));
      const hidden = PAGES.filter(noindex).map((p) => p.path);
      expect(hidden).toEqual(expect.arrayContaining(["/es/cuenta", "/en/account", "/es/admin", "/en/sign-in"]));
      for (const url of hidden) expect(blocked(url), url).toBe(false);
      for (const url of hidden) expect(blocked(`${url}/x`), url).toBe(false);
      expect(blocked("/api/auth/get-session")).toBe(true);
      expect(prod.sitemap).toEqual([`${BASE}/sitemap/es.xml`, `${BASE}/sitemap/en.xml`]);
      process.env.SITE_INDEXABLE = "false";
      expect([robots().rules].flat()[0].disallow).toBe("/");
      process.env.APP_ENV = "development";
      delete process.env.SITE_INDEXABLE;
      expect([robots().rules].flat()[0].disallow).toBe("/");
    } finally {
      process.env = env;
    }
  });
});

describe("datos estructurados (JSON-LD)", () => {
  const parse = (data: Parameters<typeof jsonLdHtml>[0]) => JSON.parse(jsonLdHtml(data)) as Record<string, unknown>[];

  it("la portada dice qué sitio es y quién lo publica, sin un buscador que no tiene dirección", () => {
    for (const locale of LOCALES) {
      const items = parse(homeJsonLd(locale, "Descripción"));
      expect(items.map((i) => i["@type"])).toEqual(["WebSite", "Organization"]);
      expect(items[0].url).toBe(`${BASE}/${locale}`);
      expect(items[0].inLanguage).toBe(locale);
      expect(items[0]).not.toHaveProperty("potentialAction");
      expect(items[1].logo).toBe(`${BASE}/apple-icon.png`);
      expect((items[0].publisher as Record<string, string>)["@id"]).toBe(items[1]["@id"]);
    }
  });

  it("cada herramienta: aplicación web con su precio real, migas y las preguntas que se ven, sin valoraciones", () => {
    const priceOf = (offers: unknown) =>
      [offers]
        .flat()
        .map((o) => (o as { price: string }).price)
        .sort();
    for (const locale of LOCALES) {
      for (const tool of TOOLS) {
        const faq = toolContent(locale, tool.slug_es)?.faq ?? [];
        const crumbs = [
          { name: "Inicio", href: `/${locale}` },
          { name: nameOf(tool, locale), href: `/${locale}/${slugOf(tool, locale)}` },
        ];
        const items = parse(toolJsonLd({ tool, locale, crumbs, faq, passName: "Pase" }));
        const [app, breadcrumb, faqPage] = items;
        expect(app["@type"]).toBe("WebApplication");
        expect(JSON.stringify(items)).not.toMatch(/aggregateRating|"review"/);
        const pricing = passPricing(clientSpec(tool, locale));
        expect(priceOf(app.offers), tool.slug_es).toEqual(
          pricing === "free" ? ["0"] : pricing === "pass" ? ["1.00"] : ["0", "1.00"],
        );
        for (const o of [app.offers].flat()) expect((o as { priceCurrency: string }).priceCurrency).toBe("EUR");
        const target = (tool.canonical_of && toolBySlugEs(tool.canonical_of)) || tool;
        expect(app.url).toBe(`${BASE}/${locale}/${slugOf(target, locale)}`);
        expect(breadcrumb["@type"]).toBe("BreadcrumbList");
        const list = breadcrumb.itemListElement as { position: number; name: string; item: string }[];
        expect(list.map((e) => e.position)).toEqual([1, 2]);
        expect(list.map((e) => e.item)).toEqual(crumbs.map((c) => `${BASE}${c.href}`));
        if (faq.length) {
          expect(faqPage["@type"]).toBe("FAQPage");
          const questions = faqPage.mainEntity as { name: string; acceptedAnswer: { text: string } }[];
          expect(questions.map((q) => q.name)).toEqual(faq.map((f) => f.q));
          expect(questions.map((q) => q.acceptedAnswer.text)).toEqual(faq.map((f) => f.a));
        }
      }
    }
  });

  it("el precio de las herramientas con opciones de pago y gratis sale con los dos (D-281)", () => {
    const pricing = (slug: string) => passPricing(clientSpec(toolBySlugEs(slug)!, "es"));
    expect(pricing("unir-pdf")).toBe("free");
    expect(pricing("comprimir-video")).toBe("pass");
    // Gratis a imagen o sin la IA; con el pase, el resto. Antes el JSON-LD daba la primera gratis y la segunda de pago.
    expect(pricing("convertir-desde-pdf")).toBe("mixed");
    expect(pricing("pdf-a-factura-electronica")).toBe("mixed");
  });
});
