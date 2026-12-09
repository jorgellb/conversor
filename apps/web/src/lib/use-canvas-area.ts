"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Zona de las páginas de un editor sobre lienzo: mide su ancho (para dar a las asas una zona útil en píxeles de
 * pantalla) y decide qué toques no desplazan la página.
 *
 * Con la herramienta de elegir, el lienzo deja desplazar la página con el dedo (`touch-action: manipulation`): si no,
 * en un móvil, donde la hoja ocupa toda la pantalla, no había por dónde bajar. Pero Chromium no aplica `touch-action`
 * a los elementos de dentro de un SVG, solo al `<svg>` entero, así que un objeto arrastrado con el dedo desplazaba la
 * página y el navegador cancelaba el arrastre. `hold(target)` dice si un toque empieza sobre algo que se arrastra (un
 * objeto, un asa): ese `touchstart` se cancela (escucha no pasiva) y la página se queda quieta mientras se arrastra.
 * Con dos dedos nunca se cancela, para que se pueda ampliar.
 */
export function useCanvasArea(hold: (target: Element) => boolean): {
  ref: (el: HTMLElement | null) => (() => void) | undefined;
  width: number;
} {
  const [width, setWidth] = useState(0);
  const latest = useRef(hold);
  useEffect(() => {
    latest.current = hold;
  });
  const ref = useCallback((el: HTMLElement | null) => {
    if (!el) return undefined;
    const fit = () => setWidth(el.clientWidth);
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(el);
    const onStart = (e: TouchEvent) => {
      if (e.touches.length > 1 || !(e.target instanceof Element)) return;
      if (latest.current(e.target)) e.preventDefault();
    };
    el.addEventListener("touchstart", onStart, { passive: false });
    return () => {
      observer.disconnect();
      el.removeEventListener("touchstart", onStart);
    };
  }, []);
  return { ref, width };
}
