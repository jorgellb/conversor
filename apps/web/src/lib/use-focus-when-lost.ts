"use client";

import { useEffect, useRef } from "react";

/**
 * Lleva el foco a lo que acaba de aparecer (el enlace de descarga de un resultado) si el foco se había perdido: el
 * botón que lo pidió se desactiva mientras trabaja y el navegador deja el foco en `<body>`, así que con el teclado o
 * un lector de pantalla no había manera de saber que el resultado estaba listo. Si el foco sigue en otro control (se
 * está escribiendo y el resultado se rehace solo), no se toca.
 */
export function useFocusWhenLost<T extends HTMLElement>(appeared: unknown) {
  const ref = useRef<T>(null);
  useEffect(() => {
    if (!appeared) return;
    const active = document.activeElement;
    if (!active || active === document.body) ref.current?.focus();
  }, [appeared]);
  return ref;
}
