// Tapar partes de una imagen (censurar-imagen, D-449). Aparte, sin importar nada: la página enseña el resultado con estas
// mismas funciones.
export interface Zone {
  x: number;
  y: number;
  width: number;
  height: number;
}

export type HideStyle = "tapar" | "pixelar" | "difuminar";

/** Cuadros en el lado largo de cada zona. Con tan pocos no se reconoce una cara ni se puede rehacer un número. */
const CELLS = 8;

const within = (n: number, low: number, high: number) => Math.min(high, Math.max(low, n));

/** Una zona por línea: izquierda, arriba, ancho y alto. `null` si alguna línea no se entiende. */
export function parseZones(text: string): Zone[] | null {
  const zones: Zone[] = [];
  for (const line of text.split(/[\n;]+/)) {
    if (!line.trim()) continue;
    const m = /^\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)[\s,]+(\d+)\s*$/.exec(line);
    if (!m) return null;
    const [x, y, width, height] = m.slice(1).map(Number);
    zones.push({ x, y, width, height });
  }
  return zones;
}

export const formatZones = (zones: Zone[]): string =>
  zones.map((z) => [z.x, z.y, z.width, z.height].map(Math.round).join(", ")).join("\n");

/** Lo que queda de la zona dentro de la imagen, en píxeles enteros y sin dejar fuera ninguno a medias; `null` si nada. */
export function zoneInside(z: Zone, image: { width: number; height: number }): Zone | null {
  const left = within(Math.floor(z.x), 0, image.width);
  const top = within(Math.floor(z.y), 0, image.height);
  const right = within(Math.ceil(z.x + z.width), 0, image.width);
  const bottom = within(Math.ceil(z.y + z.height), 0, image.height);
  return right > left && bottom > top ? { x: left, y: top, width: right - left, height: bottom - top } : null;
}

/**
 * Tapa los píxeles de una zona, que llegan ya recortados. Difuminar no es un desenfoque de los de siempre, que en parte se
 * puede deshacer: es el mismo pixelado con el paso de un cuadro a otro suavizado, así que tampoco guarda nada más.
 */
export function hidePixels(
  px: { width: number; height: number; data: Uint8ClampedArray | Uint8Array },
  style: HideStyle,
  color: readonly [number, number, number],
): void {
  const { width, height, data } = px;
  if (style === "tapar") {
    for (let i = 0; i < data.length; i += 4) {
      data[i] = color[0];
      data[i + 1] = color[1];
      data[i + 2] = color[2];
      data[i + 3] = 255;
    }
    return;
  }
  const side = Math.max(width, height) / CELLS;
  const cols = within(Math.round(width / side), 1, width);
  const rows = within(Math.round(height / side), 1, height);
  // Color medio de cada cuadro; lo transparente no da color.
  const sums = new Float64Array(cols * rows * 5);
  const col = Uint16Array.from({ length: width }, (_, x) => Math.floor((x * cols) / width));
  for (let y = 0; y < height; y += 1) {
    const row = Math.floor((y * rows) / height) * cols;
    for (let x = 0; x < width; x += 1) {
      const i = (y * width + x) * 4;
      const s = (row + col[x]) * 5;
      const a = data[i + 3];
      sums[s] += data[i] * a;
      sums[s + 1] += data[i + 1] * a;
      sums[s + 2] += data[i + 2] * a;
      sums[s + 3] += a;
      sums[s + 4] += 1;
    }
  }
  const cells = new Float64Array(cols * rows * 4);
  for (let c = 0; c < cols * rows; c += 1) {
    const [s, o] = [c * 5, c * 4];
    const a = sums[s + 3];
    for (let k = 0; k < 3; k += 1) cells[o + k] = a ? sums[s + k] / a : 0;
    cells[o + 3] = a / sums[s + 4];
  }
  /** Los dos cuadros vecinos de un punto y cuánto pesa el segundo. */
  const between = (n: number, length: number, count: number) => {
    if (style === "pixelar") {
      const at = Math.floor((n * count) / length);
      return [at, at, 0] as const;
    }
    const p = within(((n + 0.5) * count) / length - 0.5, 0, count - 1);
    const at = Math.floor(p);
    const t = p - at;
    return [at, Math.min(count - 1, at + 1), t * t * (3 - 2 * t)] as const;
  };
  const across = Array.from({ length: width }, (_, x) => between(x, width, cols));
  for (let y = 0; y < height; y += 1) {
    const [r0, r1, v] = between(y, height, rows);
    for (let x = 0; x < width; x += 1) {
      const [c0, c1, u] = across[x];
      const i = (y * width + x) * 4;
      for (let k = 0; k < 4; k += 1) {
        const top = cells[(r0 * cols + c0) * 4 + k] * (1 - u) + cells[(r0 * cols + c1) * 4 + k] * u;
        const bottom = cells[(r1 * cols + c0) * 4 + k] * (1 - u) + cells[(r1 * cols + c1) * 4 + k] * u;
        data[i + k] = Math.round(top * (1 - v) + bottom * v);
      }
    }
  }
}
