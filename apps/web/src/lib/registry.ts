// Registro de herramientas generado por scripts/export_registry.py (5.2). Solo se importa en el servidor.
import registryJson from "@conversor/registry/registry.json";

import type { Locale } from "@/i18n/routing";

import { passPricing } from "./pass";

export interface JsonSchemaProp {
  type?: string | string[];
  enum?: (string | number)[];
  default?: unknown;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  minLength?: number;
  maxLength?: number;
  pattern?: string;
  items?: JsonSchemaProp;
  maxItems?: number;
  anyOf?: JsonSchemaProp[];
  writeOnly?: boolean;
  format?: string;
  title?: string;
  "x-title"?: Record<Locale, string>;
  "x-labels"?: Record<string, Record<Locale, string>>;
  "x-advanced"?: boolean;
  "x-show-if"?: Record<string, unknown[]>;
  /** Control concreto: «textarea», «datetime-local», «email», «tel» o «url». */
  "x-widget"?: string;
}

export interface ToolSpec {
  /** Identificador de la herramienta y, si no hay `path_es`, su dirección en español: para enlazarla, `slugOf`. */
  slug_es: string;
  slug_en: string;
  name_es: string;
  name_en: string;
  summary_es: string;
  summary_en: string;
  category: string;
  where: "client" | "server" | "hybrid";
  worker_group: string;
  cost_class: "light" | "heavy" | "ai";
  /** Clase de las tareas diarias que gasta con sus opciones por defecto (imagen-a-excel: heavy aunque sea de IA, D-161). */
  task_class?: "light" | "heavy" | "ai";
  /** Opciones con las que es ligera (D-281). */
  light_when?: Record<string, unknown[]>[];
  inputs: string[];
  outputs: string[];
  phase: string;
  launch: boolean;
  /** Apagada por defecto (D-134): solo la enciende TOOL_<SLUG>_ENABLED=true. */
  default_enabled: boolean;
  indexable: boolean;
  max_files: number;
  /** Vídeo (9.3, D-241): solo en planes con vídeo (el pase); la API lo rechaza antes de encolar. */
  needs_video?: boolean;
  secret_fields: string[];
  related: string[];
  /** Alias (como pub-a-pdf): la página existe, pero su URL canónica es la de esta herramienta y no sale en listados. */
  canonical_of?: string | null;
  /** Dirección en español de una herramienta que ha cambiado de nombre (redactar-pdf, en /es/censurar-pdf). */
  path_es?: string;
  /** Opción booleana que enciende la IA (imagen-a-excel, D-161): apagada, ni cuenta ni consentimiento ni peticiones. */
  ai_option?: string | null;
  options_schema: { properties: Record<string, JsonSchemaProp>; required?: string[] };
}

export interface PlanLimits {
  [key: string]: number | string | boolean | null;
}

export interface Category {
  id: string;
  es: string;
  en: string;
}

const data = registryJson as unknown as {
  tools: ToolSpec[];
  plans: Record<string, PlanLimits>;
  categories: Category[];
};

export const TOOLS: ToolSpec[] = data.tools;
export const PLANS = data.plans;
export const CATEGORIES = data.categories;

export function slugOf(tool: ToolSpec, locale: Locale): string {
  return locale === "en" ? tool.slug_en : (tool.path_es ?? tool.slug_es);
}

export function nameOf(tool: ToolSpec, locale: Locale): string {
  return locale === "en" ? tool.name_en : tool.name_es;
}

export function summaryOf(tool: ToolSpec, locale: Locale): string {
  return locale === "en" ? tool.summary_en : tool.summary_es;
}

export function findTool(slug: string, locale?: Locale): ToolSpec | undefined {
  return TOOLS.find((t) => (locale ? slugOf(t, locale) === slug : t.slug_es === slug || t.slug_en === slug));
}

export function toolBySlugEs(slug: string): ToolSpec | undefined {
  return TOOLS.find((t) => t.slug_es === slug);
}

/** Lo que necesita el navegador para ejecutar la herramienta (sin el resto del registro). */
export function clientSpec(tool: ToolSpec, locale: Locale) {
  return {
    slug: tool.slug_es,
    localSlug: slugOf(tool, locale),
    name: nameOf(tool, locale),
    where: tool.where,
    costClass: tool.cost_class,
    taskClass: tool.task_class ?? tool.cost_class,
    lightWhen: tool.light_when ?? [],
    aiOption: tool.ai_option ?? null,
    inputs: tool.inputs,
    outputs: tool.outputs,
    maxFiles: tool.max_files,
    needsVideo: Boolean(tool.needs_video),
    secretFields: tool.secret_fields,
    schema: tool.options_schema,
  };
}

export type ClientSpec = ReturnType<typeof clientSpec>;

/**
 * Lo que cuesta la herramienta con la regla del pase de la API (D-281): gratis, con el pase o según las opciones. Es la
 * única regla de la web: la usan sus metadatos y su JSON-LD, la portada, la página de precios y los menús
 * (test/pase-paginas.test.ts lo vigila). Antes la portada y los precios contaban por la clase de coste.
 */
export function toolPricing(tool: ToolSpec): "free" | "pass" | "mixed" {
  return passPricing(clientSpec(tool, "es"));
}

/** Pide el pase con sus opciones por defecto o con alguna otra (convertir-desde-pdf: gratis solo a imagen). */
export function usesPass(tool: ToolSpec): boolean {
  return toolPricing(tool) !== "free";
}
