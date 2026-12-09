"use client";

import { type RefObject, useEffect } from "react";

/**
 * Barras de herramientas fijas de los editores, debajo de la cabecera.
 *
 * La cabecera es fija desde sm (`--header-h`, D-272) y las barras se quedaban en `top: 0`, detrás de ella: al bajar
 * por el documento las herramientas desaparecían. La barra se fija en `STICKY_BAR_TOP` y los paneles laterales,
 * debajo de la cabecera y de la barra, cuyo alto (que cambia con las filas que ocupa) se publica con `stickyBarRef`.
 */

/** Clase de Tailwind para fijar la barra justo debajo de la cabecera. */
export const STICKY_BAR_TOP = "top-[var(--header-h)]";

/**
 * Filas de la barra. En el móvil ocupaba cuatro o cinco filas (más de 200 px de una pantalla de 844) y, fija arriba,
 * tapaba media página: bajo sm va en una sola fila que se desliza en horizontal, sin perder ningún control.
 */
export const STICKY_BAR_ROW =
  "flex items-center gap-2 max-sm:overflow-x-auto max-sm:overscroll-x-contain sm:flex-wrap [&>*]:shrink-0";

/** El grupo del final (deshacer, borrar…): en el móvil se queda a la vista en el borde derecho al deslizar la fila. */
export const STICKY_BAR_END = "ml-auto flex gap-2 max-sm:sticky max-sm:right-0 max-sm:border-l max-sm:pl-2";

/** Paneles laterales fijos desde lg: debajo de la cabecera y de la barra, y sin salirse de la pantalla. */
export const STICKY_PANEL_LG =
  "lg:sticky lg:top-[calc(var(--header-h)_+_var(--barra-h,0px)_+_1rem)] lg:max-h-[calc(100vh_-_var(--header-h)_-_var(--barra-h,0px)_-_2rem)] lg:self-start lg:overflow-y-auto";

/**
 * Referencia para la barra: escribe su alto en `--barra-h` del contenedor y lo mantiene al día si cambia de filas.
 * Es una función estable (no se crea en cada render), así que React solo la llama al montar y desmontar la barra.
 */
export function stickyBarRef(el: HTMLElement | null): (() => void) | undefined {
  const parent = el?.parentElement;
  if (!el || !parent) return undefined;
  const apply = () => parent.style.setProperty("--barra-h", `${el.offsetHeight}px`);
  apply();
  const observer = new ResizeObserver(apply);
  observer.observe(el);
  return () => {
    observer.disconnect();
    parent.style.removeProperty("--barra-h");
  };
}

/** Margen entre lo que se trae a la vista y la barra o el panel fijos que lo taparían. */
const SCROLL_GAP = 12;

/**
 * Lo que el navegador trae a la vista (el objeto que recibe el foco con Tab, `scrollIntoView`) se queda debajo de la
 * barra fija de arriba o del panel pegado abajo en el móvil (las propiedades del diseñador de formularios, D-345): a la
 * vista para el navegador y tapado para la persona. Mientras el editor está montado, el documento reserva esos dos
 * huecos con `scroll-padding` (el de arriba se suma a la cabecera, como en `globals.css`); el de abajo, solo mientras
 * el panel está pegado (`position: sticky`). Se recalcula si cambian de alto y cuando cambia `key` (p. ej., al pegarse).
 */
export function useStickyScrollPadding(
  bar: RefObject<HTMLElement | null>,
  panel: RefObject<HTMLElement | null>,
  key: unknown,
): void {
  useEffect(() => {
    const root = document.documentElement;
    const apply = () => {
      const top = bar.current;
      const bottom = panel.current;
      root.style.scrollPaddingTop = top ? `calc(var(--header-h) + ${top.offsetHeight + SCROLL_GAP}px)` : "";
      const pinned = bottom && getComputedStyle(bottom).position === "sticky";
      root.style.scrollPaddingBottom = pinned ? `${bottom.offsetHeight + SCROLL_GAP}px` : "";
    };
    apply();
    const observer = new ResizeObserver(apply);
    for (const el of [bar.current, panel.current]) if (el) observer.observe(el);
    return () => {
      observer.disconnect();
      root.style.scrollPaddingTop = "";
      root.style.scrollPaddingBottom = "";
    };
  }, [bar, panel, key]);
}
