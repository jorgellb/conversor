"use client";

import { api } from "./api-client";
import { readStore, writeStore } from "./runtime";

let cachedJwt: { token: string; exp: number } | null = null;

/** Al salir o borrar la cuenta: sin esto el JWT seguía valiendo en la página hasta 15 minutos (D-277). */
export function clearIdentity(): void {
  cachedJwt = null;
}

/** Si ya se sabe que hay sesión, sin preguntar a nadie: tras una tarea de servidor, el token ya se ha pedido. */
export function hasSession(): boolean {
  return cachedJwt !== null;
}

function expOf(token: string): number {
  try {
    return JSON.parse(atob(token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).exp * 1000;
  } catch {
    return 0;
  }
}

/** JWT de Better Auth si hay sesión (se renueva antes de caducar). */
export async function userToken(): Promise<string | null> {
  if (cachedJwt && cachedJwt.exp - Date.now() > 60_000) return cachedJwt.token;
  // El cliente de Better Auth se carga aquí, al pedir el token, y no con la página: lo importan la plantilla de
  // herramienta y la valoración, que van en todas las herramientas.
  const { authClient } = await import("./auth-client");
  const session = await authClient.getSession();
  if (!session.data?.user) return null;
  const res = await authClient.token();
  const token = res.data?.token;
  if (!token) return null;
  cachedJwt = { token, exp: expOf(token) };
  return token;
}

const ANON_KEY = "conversor:anon";

/** Token anónimo de 24 h; pide Turnstile solo cuando hace falta (5.1). */
export async function anonToken(solveTurnstile: () => Promise<string>): Promise<string> {
  const stored = readStore<{ token: string; until: number } | null>(ANON_KEY, null);
  if (stored && stored.until - Date.now() > 10 * 60_000) return stored.token;
  const turnstileToken = await solveTurnstile();
  const res = await api<{ token: string; expires_in: number }>("/v1/session/anon", {
    method: "POST",
    body: { turnstile_token: turnstileToken },
  });
  writeStore(ANON_KEY, { token: res.token, until: Date.now() + res.expires_in * 1000 });
  return res.token;
}

/** El token que ya hay (de la cuenta o anónimo), sin pedir nada a la persona. */
export async function existingToken(): Promise<string | null> {
  const user = await userToken();
  if (user) return user;
  const stored = readStore<{ token: string; until: number } | null>(ANON_KEY, null);
  return stored && stored.until > Date.now() ? stored.token : null;
}

/**
 * El mismo token o, si está a punto de caducar (el de la cuenta dura 15 minutos), uno nuevo: una subida o una tarea largas
 * acababan en «Hace falta identificarse» (D-287). Los que no llevan caducidad legible se dejan como están.
 */
export async function renewedToken(token: string): Promise<string> {
  const exp = expOf(token);
  if (!exp || exp - Date.now() > 60_000) return token;
  return (await existingToken().catch(() => null)) ?? token;
}

export async function identityToken(solveTurnstile: () => Promise<string>): Promise<string> {
  return (await userToken()) ?? anonToken(solveTurnstile);
}
