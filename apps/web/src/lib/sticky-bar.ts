"use client";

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
