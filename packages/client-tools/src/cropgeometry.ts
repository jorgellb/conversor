// Qué trozo de la imagen se conserva (recortar-imagen, D-447). Aparte, sin importar nada: también lo usa el recuadro de la página.
export interface Size {
  width: number;
  height: number;
}
export interface Area extends Size {
  x: number;
  y: number;
}

/** Las opciones que dicen qué trozo se queda. */
export interface CropRegion {
  /** «libre», «original» o «ancho:alto». */
  proporcion: string;
  izquierda: number;
  superior: number;
  /** 0: hasta el borde (libre) o lo más grande que quepa, centrado (con proporción). */
  ancho: number;
  /** Solo en libre: con una proporción, sale del ancho. */
  alto: number;
}

/** Ancho entre alto, o `null` si el recuadro es libre. */
export function cropRatio(proporcion: string, image: Size): number | null {
  if (proporcion === "original") return image.width / image.height;
  const m = /^(\d+):(\d+)$/.exec(proporcion);
  return m ? Number(m[1]) / Number(m[2]) : null;
}

const within = (n: number, low: number, high: number) => Math.min(high, Math.max(low, n));

/** El mayor recuadro de esa proporción que cabe en `width` × `height`, en píxeles enteros. */
function largest(width: number, height: number, ratio: number): Size {
  const w = Math.min(width, height * ratio);
  return { width: Math.max(1, Math.round(w)), height: within(Math.round(w / ratio), 1, height) };
}

/**
 * El trozo que se conserva, siempre dentro de la imagen. Los píxeles son los de la primera (`first`): en otra de distinto
 * tamaño se toma la misma parte en proporción.
 */
export function cropArea(image: Size, o: CropRegion, first: Size = image): Area {
  const kx = image.width / first.width;
  const ky = image.height / first.height;
  const x = within(Math.round(o.izquierda * kx), 0, image.width - 1);
  const y = within(Math.round(o.superior * ky), 0, image.height - 1);
  const ratio = cropRatio(o.proporcion, image);
  if (ratio === null)
    return {
      x,
      y,
      width: o.ancho > 0 ? within(Math.round(o.ancho * kx), 1, image.width - x) : image.width - x,
      height: o.alto > 0 ? within(Math.round(o.alto * ky), 1, image.height - y) : image.height - y,
    };
  if (o.ancho <= 0) {
    const size = largest(image.width - x, image.height - y, ratio);
    // Sin esquina elegida, centrado.
    return {
      ...size,
      x: o.izquierda > 0 ? x : Math.floor((image.width - size.width) / 2),
      y: o.superior > 0 ? y : Math.floor((image.height - size.height) / 2),
    };
  }
  const size = largest(Math.min(Math.max(1, Math.round(o.ancho * kx)), image.width - x), image.height - y, ratio);
  return { x, y, ...size };
}
