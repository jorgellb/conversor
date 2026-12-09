// Regla del pase de 24 h (D-273 y D-281), la misma que `ToolSpec.needs_pass` en la API. Sin «use client»: la usan también
// las páginas que se generan en el servidor.
type Schema = { properties?: Record<string, { default?: unknown }> };
export type PassSpec = {
  costClass: string;
  needsVideo: boolean;
  aiOption: string | null;
  taskClass?: string;
  lightWhen?: Record<string, unknown[]>[];
  schema?: Schema;
};

/** Lo que la API cobra con el pase: vídeo, lo pesado y lo que llama a la IA; lo que falte en `options` va por defecto. */
export function needsPass(spec: PassSpec, options: Record<string, unknown>): boolean {
  const value = (key: string) => options[key] ?? spec.schema?.properties?.[key]?.default;
  if (spec.needsVideo) return true;
  if (spec.aiOption ? value(spec.aiOption) === true : spec.costClass === "ai") return true;
  if (spec.lightWhen?.some((rule) => Object.entries(rule).every(([key, allowed]) => allowed.includes(value(key)))))
    return false;
  return (spec.taskClass ?? spec.costClass) !== "light";
}
