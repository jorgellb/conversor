"use client";

import { useSyncExternalStore } from "react";

const QUERY = "(pointer: coarse)";

function subscribe(onChange: () => void) {
  const media = window.matchMedia(QUERY);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}

/**
 * Si el puntero principal es un dedo (móvil, tableta): para no dar ayudas de teclado que no sirven ni atajos que
 * estorban, como Intro para enviar cuando el teclado de la pantalla no tiene Mayúsculas + Intro. En el servidor, no.
 */
export function useCoarsePointer(): boolean {
  return useSyncExternalStore(
    subscribe,
    () => window.matchMedia(QUERY).matches,
    () => false,
  );
}
