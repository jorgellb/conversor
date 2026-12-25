// Valor inicial de una opción en el idioma de la página.
import type { JsonSchemaProp } from "./registry";

/**
 * Valores por defecto en español de campos de texto libre que las herramientas también entienden en inglés. En la página
 * en inglés el campo «Pages» enseñaba «todas» (unas 50 herramientas), la página de la firma «ultima», la marca de agua
 * «CONFIDENCIAL», la de las fotos «MUESTRA», texto-a-stl «Hola» y el patrón de las partes de dividir-pdf «{nombre}-{n}». Los rangos
 * (`core/options.py`, `client-tools/ranges.ts`) admiten «all», la firma «last» y el patrón (`partName` en
 * `client-tools/pages.ts`) `{name}`, `{from}` y `{to}`; la marca de agua y texto-a-stl son el texto que se escribe en
 * el resultado. El registro y la API no cambian.
 */
const EN_DEFAULTS: Record<string, string> = {
  todas: "all",
  ultima: "last",
  CONFIDENCIAL: "CONFIDENTIAL",
  MUESTRA: "SAMPLE",
  Hola: "Hello",
  "{nombre}-{n}": "{name}-{n}",
};

/** Idioma del OCR (código de Tesseract) con el que empieza el formulario en cada idioma de la página. */
const OCR_LANGUAGE = { es: "spa", en: "eng" } as const;

function hasChoices(prop: JsonSchemaProp): boolean {
  return Boolean(prop.enum || prop.anyOf?.some((p) => p.enum));
}

/**
 * Lista de idiomas del OCR («idiomas» de ocr-pdf, pdf-a-word, imagen-a-texto…; unas 20 herramientas): el registro
 * empieza en español, `["spa"]` o `["spa", "eng"]`. En la página en inglés el primero es el inglés y el español, si iba
 * con otros, queda detrás: `["eng"]` y `["eng", "spa"]`. Una llamada a la API sin idiomas sigue usando el registro.
 */
function ocrLanguages(value: unknown[]): unknown[] {
  if (value[0] !== OCR_LANGUAGE.es) return value;
  if (value.length === 1) return [OCR_LANGUAGE.en];
  const rest = value.filter((l) => l !== OCR_LANGUAGE.es && l !== OCR_LANGUAGE.en);
  return [OCR_LANGUAGE.en, OCR_LANGUAGE.es, ...rest];
}

/** Valor por defecto de la opción tal como se enseña en el formulario de una página en ese idioma. */
export function pageDefault(prop: JsonSchemaProp, locale?: "es" | "en"): unknown {
  const value = prop.default ?? null;
  if (locale !== "en" || hasChoices(prop)) return value;
  if (Array.isArray(value) && prop.items?.type === "string") return ocrLanguages(value);
  if (typeof value !== "string") return value;
  return EN_DEFAULTS[value] ?? value;
}

/**
 * Si el valor del formulario sigue siendo el inicial de la página, para que las opciones recordadas solo sustituyan lo
 * que no se ha tocado. Compara el contenido y no la referencia: la lista de idiomas del OCR en inglés es nueva cada vez.
 */
export function isPageDefault(prop: JsonSchemaProp, value: unknown, locale?: "es" | "en"): boolean {
  return JSON.stringify(value ?? null) === JSON.stringify(pageDefault(prop, locale));
}
