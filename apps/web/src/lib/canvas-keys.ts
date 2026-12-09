/**
 * Teclado de los editores sobre lienzo (editar-pdf, anotar, tachar datos, firmar, el diseñador de formularios…).
 *
 * Arrastrar con el ratón o el dedo necesita una alternativa (WCAG 2.1.1 y 2.5.7): con el foco en un objeto, las
 * flechas lo mueven (1 punto, o 10 con Mayúsculas), Alt + flechas cambian su tamaño, Supr o Retroceso lo borran, Escape
 * quita la selección e Intro (o F2) edita su texto si lo tiene. Aquí solo se traduce la tecla a una acción; cada editor
 * la aplica a sus objetos. Sin React ni DOM para poder probarlo en Node.
 */

/** Paso de las flechas, en puntos de la página. */
export const SMALL_STEP = 1;
/** Paso con Mayúsculas. */
export const BIG_STEP = 10;

export type KeyLike = {
  key: string;
  shiftKey?: boolean;
  altKey?: boolean;
  ctrlKey?: boolean;
  metaKey?: boolean;
  repeat?: boolean;
};

export type CanvasAction =
  /** `first`: primera pulsación (no una tecla mantenida), para que todo el desplazamiento sea un solo «Deshacer». */
  | { kind: "move"; dx: number; dy: number; first: boolean }
  | { kind: "resize"; dw: number; dh: number; first: boolean }
  | { kind: "delete" }
  | { kind: "deselect" }
  | { kind: "edit" };

const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

/**
 * Acción de una tecla sobre el objeto elegido, o `null` si la tecla no es del lienzo (y debe seguir su camino: Tab,
 * Ctrl+Z, las letras…). `resizable`: si el objeto cambia de tamaño con el ratón, también con Alt + flechas; si no, Alt +
 * flechas no hace nada (no se mueve por sorpresa). `editable`: si Intro o F2 abren su texto.
 */
export function canvasKeyAction(
  e: KeyLike,
  { resizable = false, editable = false }: { resizable?: boolean; editable?: boolean } = {},
): CanvasAction | null {
  if (e.ctrlKey || e.metaKey) return null;
  const arrow = ARROWS[e.key];
  if (arrow) {
    const step = e.shiftKey ? BIG_STEP : SMALL_STEP;
    const first = !e.repeat;
    if (e.altKey) return resizable ? { kind: "resize", dw: arrow[0] * step, dh: arrow[1] * step, first } : null;
    return { kind: "move", dx: arrow[0] * step, dy: arrow[1] * step, first };
  }
  if (e.altKey) return null;
  switch (e.key) {
    case "Delete":
    case "Backspace":
      return { kind: "delete" };
    case "Escape":
      return { kind: "deselect" };
    case "Enter":
    case "F2":
      return editable && !e.shiftKey ? { kind: "edit" } : null;
    default:
      return null;
  }
}

/** Posición (y tamaño) redondeados para decirlos en voz alta: «120, 300 · 160 × 20». */
export function roundBox(box: { x: number; y: number; width: number; height: number }) {
  return {
    x: Math.round(box.x),
    y: Math.round(box.y),
    w: Math.round(box.width),
    h: Math.round(box.height),
  };
}

/**
 * Zona útil de un asa en unidades del lienzo: al menos 24 px de pantalla (WCAG 2.5.8), 32 con el dedo. `unit` es lo
 * que mide un píxel de pantalla en unidades del lienzo (el ancho del `viewBox` entre el ancho que ocupa en pantalla).
 */
export function handleZone(unit: number, coarse: boolean): number {
  return (coarse ? 32 : 24) * unit;
}

/**
 * Rectángulo que se pulsa para el asa de la esquina inferior derecha de un objeto de `width` × `height`, con el asa en
 * `[cx, cy]`: mide `zone` de lado, pero hacia dentro del objeto entra como mucho un tercio de su tamaño. Si no, en un
 * objeto pequeño (una casilla, una marca ✓) con el dedo, el asa lo tapaba entero y ya no se podía mover, solo
 * redimensionar.
 */
export function cornerZone(
  [cx, cy]: [number, number],
  { width, height }: { width: number; height: number },
  zone: number,
): { x: number; y: number; width: number; height: number } {
  const inX = Math.min(zone / 2, width / 3);
  const inY = Math.min(zone / 2, height / 3);
  return { x: cx - inX, y: cy - inY, width: zone, height: zone };
}
