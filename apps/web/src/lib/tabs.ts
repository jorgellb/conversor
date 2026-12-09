import type { KeyboardEvent } from "react";

/** Índice de la pestaña a la que lleva una tecla (flechas, Inicio y Fin, con vuelta al principio), o -1 si no mueve. */
export function nextTabIndex(key: string, current: number, count: number): number {
  if (count < 1 || current < 0) return -1;
  switch (key) {
    case "ArrowRight":
    case "ArrowDown":
      return (current + 1) % count;
    case "ArrowLeft":
    case "ArrowUp":
      return (current - 1 + count) % count;
    case "Home":
      return 0;
    case "End":
      return count - 1;
    default:
      return -1;
  }
}

/**
 * Teclado de una lista de pestañas (patrón de WAI-ARIA con activación automática): las flechas, Inicio y Fin llevan
 * el foco a otra pestaña y la eligen. Va en el `onKeyDown` del elemento con `role="tablist"`; cada pestaña lleva
 * `tabIndex={elegida ? 0 : -1}` para que el tabulador entre en la elegida y salga de la lista de un salto.
 */
export function onTablistKeyDown(e: KeyboardEvent<HTMLElement>) {
  const tabs = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]:not([disabled])'));
  const next = nextTabIndex(e.key, tabs.indexOf(document.activeElement as HTMLElement), tabs.length);
  if (next < 0) return;
  e.preventDefault();
  tabs[next].focus();
  tabs[next].click();
}
