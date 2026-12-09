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
 * tapaba media página: bajo sm va en una sola fila, con los botones en `STICKY_BAR_SCROLL`, que se desliza en
 * horizontal, y el grupo del final (`STICKY_BAR_END`) fuera de ella, siempre a la vista.
 */
export const STICKY_BAR_ROW = "flex items-center gap-2 sm:flex-wrap";

/**
 * Los botones de la barra salvo el grupo del final. En el móvil, la parte que se desliza; desde sm no existe como caja
 * (`contents`) y sus botones se reparten en filas como hijos de la barra. Antes el grupo del final iba pegado (`sticky`)
 * encima de la fila deslizable: tapaba el botón que recibía el foco con Tab (WCAG 2.4.11) y dejaba los del borde con
 * menos de 24 px a la vista (2.5.8).
 */
export const STICKY_BAR_SCROLL =
  "flex min-w-0 flex-1 items-center gap-2 overflow-x-auto overscroll-x-contain sm:contents [&>*]:shrink-0";

/**
 * `onFocus` de `STICKY_BAR_SCROLL`: trae entero a la vista, dentro de la fila que se desliza, el botón que recibe el
 * foco. Chromium solo desplaza la fila si el botón está fuera del todo; uno a medias quedaba cortado o debajo del grupo
 * del final (WCAG 2.4.11). Solo mueve la fila en horizontal, nunca la página.
 */
export function revealInBarScroll(event: { currentTarget: HTMLElement; target: EventTarget }): void {
  const row = event.currentTarget;
  if (!(event.target instanceof HTMLElement) || row.scrollWidth <= row.clientWidth) return;
  const box = row.getBoundingClientRect();
  const item = event.target.getBoundingClientRect();
  const margin = 8;
  if (item.left < box.left) row.scrollLeft -= box.left - item.left + margin;
  else if (item.right > box.right) row.scrollLeft += item.right - box.right + margin;
}

/** El grupo del final (deshacer, borrar…): en el móvil, al lado de la fila que se desliza, siempre a la vista. */
export const STICKY_BAR_END = "ml-auto flex shrink-0 gap-2 max-sm:border-l max-sm:pl-2";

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

/** Fija o pegada: lo que tapa al desplazarse. Las barras que solo se pegan desde `sm` (lector) no reservan en el móvil. */
const pinned = (el: HTMLElement | null | undefined): el is HTMLElement =>
  !!el && /^(sticky|fixed)$/.test(getComputedStyle(el).position);

/**
 * Lo que el navegador trae a la vista (el objeto que recibe el foco con Tab, `scrollIntoView`) se queda debajo de la
 * barra fija de arriba o del panel pegado abajo en el móvil (las propiedades del diseñador de formularios, D-345): a la
 * vista para el navegador y tapado para la persona (WCAG 2.4.11). Mientras la vista está montada, el documento reserva
 * esos dos huecos con `scroll-padding` (el de arriba se suma a la cabecera, como en `globals.css`), cada uno solo
 * mientras su elemento está fijo o pegado. Se recalcula si cambian de alto y cuando cambia `key` (p. ej., al pegarse el
 * panel o al montarse la barra). Lo usan los editores, el lector y escribir-pdf; quien no tiene panel abajo pasa
 * `null`. La barra de secciones de los apartados lo hace en `globals.css` (`.sec-bar`), que vale antes de hidratar.
 */
export function useStickyScrollPadding(
  bar: RefObject<HTMLElement | null>,
  panel: RefObject<HTMLElement | null> | null,
  key: unknown,
): void {
  useEffect(() => {
    const root = document.documentElement;
    const apply = () => {
      const top = bar.current;
      const bottom = panel?.current;
      root.style.scrollPaddingTop = pinned(top) ? `calc(var(--header-h) + ${top.offsetHeight + SCROLL_GAP}px)` : "";
      root.style.scrollPaddingBottom = pinned(bottom) ? `${bottom.offsetHeight + SCROLL_GAP}px` : "";
    };
    apply();
    const observer = new ResizeObserver(apply);
    for (const el of [bar.current, panel?.current]) if (el) observer.observe(el);
    return () => {
      observer.disconnect();
      root.style.scrollPaddingTop = "";
      root.style.scrollPaddingBottom = "";
    };
  }, [bar, panel, key]);
}
