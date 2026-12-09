// Texto de un error para la persona (5.3, D-336): el mismo mecanismo que `message()` de core/errors.py.
// El servidor manda el texto ya traducido; las herramientas del navegador mandan el código y un detalle con forma de
// clave («rotate_90» o «clave:valores», como «page_missing:12>10»), que se traduce con `errors.details.<clave>`.

/** Lo que hace falta de `useTranslations("errors")`. */
export interface ErrorTranslator {
  (key: string, values?: Record<string, string>): string;
  has(key: string): boolean;
}

const DETAIL_RE = /^([a-z][a-z0-9_]*)(?::([\s\S]*))?$/;

/** `{need, max, pages}` de «clave:need>max», como en el servidor: `pages` son los valores enteros. */
export function detailValues(values: string): Record<"need" | "max" | "pages", string> {
  const cut = values.indexOf(">");
  return cut < 0
    ? { need: values, max: "", pages: values }
    : { need: values.slice(0, cut), max: values.slice(cut + 1), pages: values };
}

/** Lo que una vista guarda de un error para enseñarlo con `errorText`: código, detalle y, si lo hay, texto del servidor. */
export interface ErrorParts {
  code: string;
  detail?: string;
  message?: string;
}

/**
 * Código y detalle de un error de herramienta: `ClientToolError` del worker o `ToolError` de client-tools en la página.
 * Un error sin código (un fallo inesperado) toma `fallback`.
 */
export function toolErrorParts(err: unknown, fallback = "INTERNAL"): { code: string; detail?: string } {
  const code = err instanceof Error ? (err as { code?: unknown }).code : undefined;
  return typeof code === "string" ? { code, detail: (err as Error).message } : { code: fallback };
}

/** El texto del detalle si es una clave conocida; `null` si no (un nombre de archivo, una nota para el registro). */
export function detailText(te: ErrorTranslator, detail?: string): string | null {
  const m = DETAIL_RE.exec(detail ?? "");
  return m && te.has(`details.${m[1]}`) ? te(`details.${m[1]}`, detailValues(m[2] ?? "")) : null;
}

/**
 * El texto que se enseña: el del servidor si lo trae; si no, el del detalle (si tiene texto) y, si no, el del código.
 * Un detalle que no es una clave conocida (un nombre de archivo, una nota para el registro) no se enseña.
 */
export function errorText(te: ErrorTranslator, code: string, detail?: string, serverMessage?: string): string {
  if (serverMessage) return serverMessage;
  return detailText(te, detail) ?? (te.has(code) ? te(code) : te("INTERNAL"));
}
