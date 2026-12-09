// Tras un despliegue, una página abierta de antes pide trozos de código que ya no existen (D-305).

/** Cómo lo dicen webpack/Turbopack, Chrome, Safari y Firefox al no poder cargar un trozo de código. */
const STALE =
  /ChunkLoadError|Loading (?:CSS )?chunk [\w/.-]+ failed|Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i;

export function isStaleBuild(error: { name?: string; message?: string }): boolean {
  return STALE.test(`${error.name ?? ""} ${error.message ?? ""}`);
}

export const RELOADED_KEY = "conversor:reloaded-at";

/** Se recarga sola como mucho una vez por minuto: si tras recargar sigue fallando, se enseña el error y no hay bucle. */
export function mayAutoReload(last: string | null, now: number): boolean {
  if (!last) return true;
  const at = Number(last);
  return !Number.isFinite(at) || now - at > 60_000 || now < at;
}
