// Opciones que son listas (idiomas del OCR, orden de páginas de organizar-pdf): se escriben separadas por comas.
import { parsePageOrder } from "@conversor/client-tools/ranges";

/**
 * Valor de la opción a partir de lo escrito. Una lista de números admite rangos («1-3, 5, 9-7»). Si algo no se entiende,
 * se manda el texto tal cual para que la herramienta lo rechace con INVALID_OPTIONS: antes se descartaba sin avisar y,
 * en organizar-pdf, esas páginas desaparecían del resultado.
 */
export function parseListOption(text: string, integers: boolean): string[] | number[] | string {
  if (integers) {
    try {
      return parsePageOrder(text);
    } catch {
      return text;
    }
  }
  return text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

/** Texto del campo para un valor de la opción (el de por defecto, el recordado o el de un enlace). */
export function formatListOption(value: unknown): string {
  if (Array.isArray(value)) return value.join(", ");
  return typeof value === "string" ? value : "";
}

/** Lo que no se ha podido convertir en lista: el campo se marca como no válido. */
export function isInvalidListValue(value: unknown): boolean {
  return typeof value === "string";
}
