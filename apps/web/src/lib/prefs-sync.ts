"use client";

// Favoritas y recientes con cuenta (D-279): se guardan también en la API y son las mismas en todos los dispositivos.
// La primera vez en un navegador se juntan las dos listas; después manda la de la cuenta y cada cambio local se sube.
import { api } from "./api-client";
import { userToken } from "./identity";
import { DIRTY, favorites, recent, replacePrefs } from "./prefs";
import { readStore, writeStore } from "./runtime";

const MARK = "conversor:prefs-cuenta";
const PULL_EVERY = 5 * 60_000;
interface Prefs {
  favorites: string[];
  recent: string[];
}

let started: string | null = null;
let timer: number | undefined;
let applying = false;

export function merge(a: string[], b: string[], max: number): string[] {
  return [...new Set([...a, ...b])].slice(0, max);
}

const same = (a: string[], b: string[]) => a.length === b.length && a.every((x, i) => x === b[i]);

async function push(): Promise<void> {
  const token = await userToken();
  if (!token) return;
  const body = { favorites: favorites(), recent: recent() };
  await api("/v1/me/prefs", { method: "PUT", token, body });
  if (same(body.favorites, favorites()) && same(body.recent, recent())) writeStore(DIRTY, false);
}

async function pull(userId: string): Promise<void> {
  const token = await userToken();
  if (!token) return;
  const remote = await api<Prefs>("/v1/me/prefs", { token });
  const first = readStore<string | null>(MARK, null) !== userId;
  if (!first && readStore(DIRTY, false)) return push(); // lo de aquí es más nuevo
  const next: Prefs = first
    ? { favorites: merge(remote.favorites, favorites(), 100), recent: merge(recent(), remote.recent, 30) }
    : remote;
  applying = true;
  replacePrefs(next.favorites, next.recent);
  applying = false;
  writeStore(MARK, userId);
  if (first && (!same(next.favorites, remote.favorites) || !same(next.recent, remote.recent))) await push();
}

function onChange(): void {
  if (applying || !started) return;
  window.clearTimeout(timer);
  timer = window.setTimeout(() => void push().catch(() => undefined), 1500);
}

/** La llama la cabecera cuando hay sesión. Un fallo no molesta: las listas locales siguen valiendo. */
export function startPrefsSync(userId: string): void {
  if (started === userId) return;
  started = userId;
  window.addEventListener("conversor:prefs", onChange);
  const run = () => void pull(userId).catch(() => undefined);
  run();
  let last = Date.now();
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || started !== userId || Date.now() - last < PULL_EVERY) return;
    last = Date.now();
    run();
  });
}

/** Al salir: en un equipo compartido, la siguiente persona no hereda las listas de la cuenta. */
export function forgetPrefs(): void {
  started = null;
  window.clearTimeout(timer);
  window.removeEventListener("conversor:prefs", onChange);
  if (readStore<string | null>(MARK, null)) {
    replacePrefs([], []);
    writeStore(MARK, null);
  }
}
