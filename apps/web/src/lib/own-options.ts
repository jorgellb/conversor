// Opciones que son de un archivo o de lo que se escribe en él, y no preferencias de quien usa la herramienta (D-451). No se
// recuerdan de una visita a otra: «páginas: 2-5», muchas veces plegada en las opciones adicionales, se aplicaba al documento
// siguiente sin que nadie lo viera, y un IBAN o una contraseña no tienen que quedarse en el navegador.

const NAMES = new Set([
  // Qué parte del archivo.
  "paginas",
  "rango",
  "rangos",
  "por_pagina",
  "dividir_despues",
  "primera_pagina",
  "ultima_pagina",
  "total_fijo",
  "pagina_inicial",
  "pagina",
  "zonas",
  "pista",
  "inicio",
  "fin",
  "desde",
  "hasta",
  "duracion",
  "placa",
  // Qué dice el archivo de sí mismo.
  "titulo",
  "autor",
  "asunto",
  "palabras_clave",
  "fecha_creacion",
  "fecha_modificacion",
  "creador",
  "productor",
  "columna",
  "columna_latitud",
  "columna_longitud",
  "variables",
  // Lo que se hace con él, elemento a elemento.
  "items",
  "docs",
  "firmas",
  "firmantes",
  "eventos",
  "factura",
  "url",
]);

/** Las que solo lo son en algunas herramientas. */
const BY_TOOL: Record<string, readonly string[]> = {
  "recortar-imagen": ["izquierda", "superior", "ancho", "alto"],
  "girar-imagen": ["giro", "voltear"],
  "marca-de-agua-imagen": ["logo"],
  "recortar-pdf": [
    "izquierda",
    "superior",
    "derecha",
    "inferior",
    "izquierda_pares",
    "superior_pares",
    "derecha_pares",
    "inferior_pares",
  ],
  "pptx-a-imagenes": ["diapositivas"],
  "pptx-a-video": ["diapositivas"],
  "escalar-modelo-3d": ["factor", "medida_mm", "escala_x", "escala_y", "escala_z"],
  "texto-a-stl": ["texto"],
  "organizar-pdf": ["orden"],
  "cortar-modelo-3d": ["posicion"],
  "gcode-a-imagen": ["capa"],
  "generar-codigo-qr": ["texto"],
};

/** Aquí «páginas» se elige de una lista (todas, la primera, las pares…): eso sí es una costumbre. */
const PAGE_CHOICE = new Set(["convertir-imagen", "imprimir-pdf", "tiff-a-jpg"]);

/** Las que se dibujan sobre la primera imagen: con otra foto, se empieza de cero también en la misma visita. */
export const DRAWN: Record<string, readonly string[]> = {
  "recortar-imagen": BY_TOOL["recortar-imagen"],
  "censurar-imagen": ["zonas"],
};

/** En «Generar código QR», los datos que van dentro del código. */
const QR_DATA = /^(wifi|vcard|sepa|paypal|email|telefono|sms|evento)_/;

export function isOwnOption(slug: string, name: string): boolean {
  return (
    (NAMES.has(name) && !(name === "paginas" && PAGE_CHOICE.has(slug))) ||
    name.startsWith("contrasena") ||
    Boolean(BY_TOOL[slug]?.includes(name)) ||
    (slug === "generar-codigo-qr" && QR_DATA.test(name))
  );
}
