// Datos estructurados (schema.org) de la portada, las herramientas y los precios: solo lo que la página enseña, sin
// valoraciones ni precios inventados (el único precio es el pase de 24 h por 1 €, D-273).
import type { Locale } from "@/i18n/routing";
import { passPricing } from "./pass";
import { clientSpec, nameOf, summaryOf, toolBySlugEs, type ToolSpec } from "./registry";
import { SITE_NAME, toolPath, webUrl } from "./site";

type Thing = Record<string, unknown>;

/** Para `<script type="application/ld+json">`: sin `<` que pueda cerrar la etiqueta. */
export function jsonLdHtml(data: Thing | Thing[]): string {
  return JSON.stringify(data).replace(/</g, "\\u003c");
}

const organizationId = () => `${webUrl()}/#organization`;

/** Portada: el sitio y quién lo publica. Sin `SearchAction`: el buscador no tiene dirección propia (es un diálogo). */
export function homeJsonLd(locale: Locale, description: string): Thing[] {
  const base = webUrl();
  return [
    {
      "@context": "https://schema.org",
      "@type": "WebSite",
      "@id": `${base}/${locale}#website`,
      name: SITE_NAME,
      url: `${base}/${locale}`,
      description,
      inLanguage: locale,
      publisher: { "@id": organizationId() },
    },
    {
      "@context": "https://schema.org",
      "@type": "Organization",
      "@id": organizationId(),
      name: SITE_NAME,
      url: `${base}/${locale}`,
      logo: `${base}/apple-icon.png`,
    },
  ];
}

/** Precio de la herramienta: gratis, el pase o las dos cosas según las opciones (la misma regla que la API, D-281). */
export function toolOffers(tool: ToolSpec, locale: Locale, passName: string): Thing | Thing[] {
  const free = { "@type": "Offer", price: "0", priceCurrency: "EUR" };
  const pass = { "@type": "Offer", price: "1.00", priceCurrency: "EUR", name: passName };
  const pricing = passPricing(clientSpec(tool, locale));
  return pricing === "free" ? free : pricing === "pass" ? pass : [free, pass];
}

export function faqJsonLd(items: { q: string; a: string }[]): Thing {
  return {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: items.map((item) => ({
      "@type": "Question",
      name: item.q,
      acceptedAnswer: { "@type": "Answer", text: item.a },
    })),
  };
}

export function breadcrumbJsonLd(items: { name: string; href: string }[]): Thing {
  return {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: items.map((item, i) => ({
      "@type": "ListItem",
      position: i + 1,
      name: item.name,
      item: `${webUrl()}${item.href}`,
    })),
  };
}

/**
 * Herramienta: la aplicación web, sus migas (las mismas que se ven) y sus preguntas frecuentes (las que se ven).
 * `crumbs` lleva Inicio, la categoría si tiene apartado y la herramienta.
 */
export function toolJsonLd({
  tool,
  locale,
  crumbs,
  faq,
  passName,
}: {
  tool: ToolSpec;
  locale: Locale;
  crumbs: { name: string; href: string }[];
  faq: { q: string; a: string }[];
  passName: string;
}): Thing[] {
  return [
    {
      "@context": "https://schema.org",
      "@type": "WebApplication",
      name: nameOf(tool, locale),
      description: summaryOf(tool, locale),
      // Un alias (D-55) da la dirección de su herramienta, como su canonical.
      url: `${webUrl()}${toolPath(locale, (tool.canonical_of && toolBySlugEs(tool.canonical_of)) || tool)}`,
      inLanguage: locale,
      applicationCategory: "UtilitiesApplication",
      operatingSystem: "Web",
      browserRequirements: "Requires JavaScript",
      offers: toolOffers(tool, locale, passName),
      publisher: { "@id": organizationId() },
    },
    breadcrumbJsonLd(crumbs),
    ...(faq.length ? [faqJsonLd(faq)] : []),
  ];
}
