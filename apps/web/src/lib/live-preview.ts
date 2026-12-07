// Vista previa en vivo de las opciones (D-318): herramientas del navegador que cambian cómo se ve la página. Con cada
// cambio se vuelve a hacer la tarea en el navegador y se enseña la página que saldría.

export const LIVE_PREVIEW = new Set([
  "marca-de-agua-pdf",
  "numerar-paginas-pdf",
  "varias-paginas-por-hoja",
  "cambiar-tamano-pagina-pdf",
  "cortar-paginas-por-la-mitad",
]);

/** Por encima, rehacer la tarea con cada tecla ya no es inmediato (ni ligero en un móvil). */
export const LIVE_PREVIEW_MAX_MB = 10;
