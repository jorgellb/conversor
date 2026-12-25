// Por dónde se corta la imagen (dividir-imagen, D-462). Aparte, sin importar nada: también lo usa el dibujo de la página.
import type { Size } from "./cropgeometry";

export interface SplitGrid {
  modo: "partes" | "medida";
  columnas: number;
  filas: number;
  /** De cada parte: «libre» (la foto entera, sin perder nada) o «ancho:alto», centrada. */
  proporcion: string;
  /** Medida de cada parte, en píxeles. */
  ancho: number;
  alto: number;
}

/** Los cortes en horizontal y en vertical, del primer borde al último, en píxeles enteros. */
export interface Cuts {
  xs: number[];
  ys: number[];
}

const evenly = (total: number, parts: number) => {
  const n = Math.min(parts, total);
  return Array.from({ length: n + 1 }, (_, i) => Math.round((i * total) / n));
};
const every = (total: number, step: number) => {
  const cuts = Array.from({ length: Math.ceil(total / step) }, (_, i) => i * step);
  return [...cuts, total];
};
const from = (start: number, step: number, parts: number) =>
  Array.from({ length: parts + 1 }, (_, i) => start + i * step);

export function splitCuts(image: Size, o: SplitGrid): Cuts {
  if (o.modo === "medida")
    return { xs: every(image.width, Math.max(1, o.ancho)), ys: every(image.height, Math.max(1, o.alto)) };
  const m = /^(\d+):(\d+)$/.exec(o.proporcion);
  if (!m) return { xs: evenly(image.width, o.columnas), ys: evenly(image.height, o.filas) };
  // Todas iguales y lo más grandes posible; lo que sobra se recorta por igual a los dos lados.
  const ratio = Number(m[1]) / Number(m[2]);
  const cols = Math.min(o.columnas, image.width);
  const rows = Math.min(o.filas, image.height);
  const width = Math.max(1, Math.floor(Math.min(image.width / cols, (image.height / rows) * ratio)));
  const height = Math.max(1, Math.min(Math.round(width / ratio), Math.floor(image.height / rows)));
  return {
    xs: from(Math.floor((image.width - width * cols) / 2), width, cols),
    ys: from(Math.floor((image.height - height * rows) / 2), height, rows),
  };
}

export const splitCount = ({ xs, ys }: Cuts): number => (xs.length - 1) * (ys.length - 1);
