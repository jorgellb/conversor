"use client";

import { isOwnOption } from "./own-options";
import { readStore, writeStore } from "./runtime";

const FAV = "conversor:favoritas";
const RECENT = "conversor:recientes";
const FREQ = "conversor:frecuencia";
/** Hay cambios que aún no están en la cuenta (lib/prefs-sync.ts): al cambiar de página enseguida no se pierden. */
export const DIRTY = "conversor:prefs-pendientes";

export function favorites(): string[] {
  return readStore<string[]>(FAV, []);
}

export function toggleFavorite(slug: string): string[] {
  const current = favorites();
  const next = current.includes(slug) ? current.filter((s) => s !== slug) : [slug, ...current].slice(0, 100);
  writeStore(FAV, next);
  writeStore(DIRTY, true);
  window.dispatchEvent(new Event("conversor:prefs"));
  return next;
}

export function recent(): string[] {
  return readStore<string[]>(RECENT, []);
}

export function frequent(): string[] {
  const counts = readStore<Record<string, number>>(FREQ, {});
  return Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 8)
    .map(([slug]) => slug);
}

/** Se llama al terminar una tarea: alimenta «usadas recientemente» y «con frecuencia». */
export function recordUse(slug: string): void {
  writeStore(RECENT, [slug, ...recent().filter((s) => s !== slug)].slice(0, 30));
  const counts = readStore<Record<string, number>>(FREQ, {});
  counts[slug] = (counts[slug] ?? 0) + 1;
  writeStore(FREQ, counts);
  writeStore(DIRTY, true);
  window.dispatchEvent(new Event("conversor:prefs"));
}

/** Las opciones de la última vez, sin las que eran de aquel archivo; si se guardaron antes de D-451, se borran. */
export function rememberedOptions(slug: string): Record<string, unknown> {
  const key = `conversor:opciones:${slug}`;
  const saved = readStore<Record<string, unknown>>(key, {});
  const kept = Object.fromEntries(Object.entries(saved).filter(([name]) => !isOwnOption(slug, name)));
  if (Object.keys(kept).length < Object.keys(saved).length) writeStore(key, kept);
  return kept;
}

export function rememberOptions(slug: string, options: Record<string, unknown>, secretFields: string[]): void {
  const clean = Object.fromEntries(
    Object.entries(options).filter(([k]) => !secretFields.includes(k) && !isOwnOption(slug, k)),
  );
  writeStore(`conversor:opciones:${slug}`, clean);
}

/** Listas que llegan de la cuenta (lib/prefs-sync.ts). */
export function replacePrefs(fav: string[], rec: string[]): void {
  writeStore(FAV, fav);
  writeStore(RECENT, rec);
  if (!fav.length && !rec.length) writeStore(FREQ, {});
  window.dispatchEvent(new Event("conversor:prefs"));
}
