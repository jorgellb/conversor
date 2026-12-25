// Lo común de los recuadros que se dibujan sobre una foto: recortar-imagen (uno) y censurar-imagen (varios).
import type { Area, Size } from "@conversor/client-tools/cropgeometry";

export interface Point {
  x: number;
  y: number;
}
export type Corner = readonly [-1 | 0 | 1, -1 | 0 | 1];
export const HANDLES: Corner[] = [
  [-1, -1],
  [0, -1],
  [1, -1],
  [1, 0],
  [1, 1],
  [0, 1],
  [-1, 1],
  [-1, 0],
];
/** Lo que cuenta como dar en un tirador, en píxeles de pantalla: un dedo no acierta en menos. */
export const REACH = 22;
export const CURSORS: Record<string, string> = {
  "-1,-1": "nwse-resize",
  "1,1": "nwse-resize",
  "1,-1": "nesw-resize",
  "-1,1": "nesw-resize",
  "0,-1": "ns-resize",
  "0,1": "ns-resize",
  "1,0": "ew-resize",
  "-1,0": "ew-resize",
};

export const between = (n: number, low: number, high: number) => Math.min(high, Math.max(low, n));

/** El recuadro entre un punto fijo y el puntero, con su proporción si la tiene y sin salirse de la imagen. */
export function stretch(fixed: Point, to: Point, ratio: number | null, image: Size): Area {
  const right = to.x >= fixed.x;
  const down = to.y >= fixed.y;
  const roomX = right ? image.width - fixed.x : fixed.x;
  const roomY = down ? image.height - fixed.y : fixed.y;
  let width = Math.min(Math.abs(to.x - fixed.x), roomX);
  let height = Math.min(Math.abs(to.y - fixed.y), roomY);
  if (ratio) {
    width = Math.min(Math.max(width, height * ratio), roomX, roomY * ratio);
    height = width / ratio;
  }
  return { x: right ? fixed.x : fixed.x - width, y: down ? fixed.y : fixed.y - height, width, height };
}

/** Dónde está un tirador del recuadro. */
export const handleAt = (a: Area, [x, y]: Corner): Point => ({
  x: a.x + (a.width * (x + 1)) / 2,
  y: a.y + (a.height * (y + 1)) / 2,
});

export const isInside = (a: Area, p: Point) => p.x > a.x && p.x < a.x + a.width && p.y > a.y && p.y < a.y + a.height;

/** El tirador que se ha cogido, con `scale` píxeles de la foto en cada uno de la pantalla. */
export function grabbed(a: Area, p: Point, scale: number, handles: readonly Corner[] = HANDLES): Corner | null {
  const near = handles
    .map((corner) => ({ corner, d: Math.hypot(handleAt(a, corner).x - p.x, handleAt(a, corner).y - p.y) }))
    .sort((m, n) => m.d - n.d)[0];
  // En un recuadro pequeño los tiradores no pueden comerse el centro, que es de donde se mueve.
  const reach = Math.min(REACH * scale, Math.max(6 * scale, Math.min(a.width, a.height) / 3));
  return near.d <= reach ? near.corner : null;
}

/** El recuadro, movido sin salirse de la foto. */
export const moved = (a: Area, dx: number, dy: number, image: Size): Area => ({
  ...a,
  x: between(a.x + dx, 0, image.width - a.width),
  y: between(a.y + dy, 0, image.height - a.height),
});

/** El recuadro al llevar uno de sus tiradores a `p`. */
export function pulled(a: Area, [cx, cy]: Corner, p: Point, ratio: number | null, image: Size): Area {
  const fixed = handleAt(a, [-cx as -1 | 0 | 1, -cy as -1 | 0 | 1]);
  if (cx && cy) return stretch(fixed, p, ratio, image);
  // Un lado: la otra medida no cambia.
  const side = stretch(cx ? { x: fixed.x, y: a.y } : { x: a.x, y: fixed.y }, p, null, image);
  return cx ? { ...a, x: side.x, width: side.width } : { ...a, y: side.y, height: side.height };
}
