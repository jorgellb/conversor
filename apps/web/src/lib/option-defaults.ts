// Valor inicial de una opción en el idioma de la página.
import type { JsonSchemaProp } from "./registry";

/**
 * Valores por defecto en español de campos de texto libre que las herramientas también entienden en inglés. En la página
 * en inglés el campo «Pages» enseñaba «todas» (unas 50 herramientas), la página de la firma «ultima», la marca de agua
 * «CONFIDENCIAL» y texto-a-stl «Hola». Los rangos (`core/options.py`, `client-tools/ranges.ts`) admiten «all» y la
 * firma «last»; los otros dos son el texto que se escribe en el resultado. El registro y la API no cambian.
 */
const EN_DEFAULTS: Record<string, string> = {
  todas: "all",
  ultima: "last",
  CONFIDENCIAL: "CONFIDENTIAL",
  Hola: "Hello",
};

function hasChoices(prop: JsonSchemaProp): boolean {
  return Boolean(prop.enum || prop.anyOf?.some((p) => p.enum));
}

/** Valor por defecto de la opción tal como se enseña en el formulario de una página en ese idioma. */
export function pageDefault(prop: JsonSchemaProp, locale?: "es" | "en"): unknown {
  const value = prop.default ?? null;
  if (locale !== "en" || typeof value !== "string" || hasChoices(prop)) return value;
  return EN_DEFAULTS[value] ?? value;
}
