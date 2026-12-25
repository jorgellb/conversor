// Una página en blanco y negro puro (D-438, D-439): las letras y las líneas, con un corte limpio; las fotos y los
// degradados, con puntos, y el papel gris o con sombras de un escaneo, en blanco. Es la misma conversión que hace el
// servidor en `tools/pdf/blanco_y_negro.py`, donde se explican los porqués: un cambio aquí va también allí.
import { zlibSync } from "fflate";

import { crc32 } from "./dpi";
import type { Raster } from "./render";

const THRESHOLD = 160;
const CELLS_PER_INCH = 18;
/** Lo que cambia como mucho un tono de foto de un punto al de al lado; el borde de una letra cambia más. */
const SOFT_STEP = 14;

/** Imagen de un byte por punto: 0 negro y 255 blanco. */
export interface Plane {
  width: number;
  height: number;
  data: Uint8Array;
}

/** Luma BT.601 sobre fondo blanco. */
function luma(img: Raster): Plane {
  const { width, height, data } = img;
  const out = new Uint8Array(width * height);
  for (let p = 0, i = 0; p < out.length; p += 1, i += 4) {
    const y = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    out[p] = Math.round(data[i + 3] === 255 ? y : 255 + ((y - 255) * data[i + 3]) / 255);
  }
  return { width, height, data: out };
}

/** Rejilla de celdas de 1,4 mm: lo que sobra por la derecha y por abajo no se mira. */
interface Grid {
  cell: number;
  cols: number;
  rows: number;
}

/** Mayor, menor o mediana de los `size` × `size` vecinos de cada celda. */
function rank(values: ArrayLike<number>, g: Grid, size: number, pick: "max" | "min" | "median"): Float64Array {
  const out = new Float64Array(values.length);
  const r = size >> 1;
  const near: number[] = [];
  const clamp = (v: number, max: number) => (v < 0 ? 0 : v > max ? max : v);
  for (let y = 0; y < g.rows; y += 1)
    for (let x = 0; x < g.cols; x += 1) {
      near.length = 0;
      for (let dy = -r; dy <= r; dy += 1)
        for (let dx = -r; dx <= r; dx += 1)
          near.push(values[clamp(y + dy, g.rows - 1) * g.cols + clamp(x + dx, g.cols - 1)]);
      if (pick === "median") near.sort((a, b) => a - b);
      out[y * g.cols + x] = pick === "median" ? near[near.length >> 1] : Math[pick](...near);
    }
  return out;
}

/** Desenfoque de Gauss de 2 celdas. */
function blur(values: Float64Array, g: Grid): Float64Array {
  const kernel = Array.from({ length: 13 }, (_, k) => Math.exp(-((k - 6) ** 2) / 8));
  const total = kernel.reduce((a, b) => a + b);
  const pass = (src: Float64Array, stepX: number, stepY: number) => {
    const out = new Float64Array(src.length);
    for (let y = 0; y < g.rows; y += 1)
      for (let x = 0; x < g.cols; x += 1) {
        let sum = 0;
        for (let k = -6; k <= 6; k += 1) {
          const xx = Math.min(g.cols - 1, Math.max(0, x + k * stepX));
          const yy = Math.min(g.rows - 1, Math.max(0, y + k * stepY));
          sum += src[yy * g.cols + xx] * kernel[k + 6];
        }
        out[y * g.cols + x] = sum / total;
      }
    return out;
  };
  return pass(pass(values, 1, 0), 0, 1);
}

const sorted = (values: ArrayLike<number>) => Float64Array.from(values).sort();

/**
 * Si la página es papel que no llega a blanco, el papel pasa a blanco en todas partes. Es papel si el tono más claro
 * de cada celda cambia despacio y casi nada es más claro que él: si no, se borrarían las letras blancas sobre un color.
 */
function evenPaper(img: Plane, g: Grid): Plane {
  const { width, height, data } = img;
  const light = new Uint8Array(g.cols * g.rows);
  for (let y = 0; y < g.rows * g.cell; y += 1) {
    const row = Math.floor(y / g.cell) * g.cols;
    for (let cx = 0, p = y * width; cx < g.cols; cx += 1)
      for (let k = 0; k < g.cell; k += 1, p += 1) if (data[p] > light[row + cx]) light[row + cx] = data[p];
  }
  const order = sorted(light);
  if (order[order.length >> 1] >= 250 || order[Math.floor(order.length * 0.05)] < 90) return img;
  let steps = 0;
  let slow = 0;
  for (let y = 0; y < g.rows; y += 1)
    for (let x = 0; x < g.cols; x += 1) {
      const c = y * g.cols + x;
      for (const next of [x + 1 < g.cols ? c + 1 : -1, y + 1 < g.rows ? c + g.cols : -1]) {
        if (next < 0) continue;
        steps += 1;
        if (Math.abs(light[next] - light[c]) <= 8) slow += 1;
      }
    }
  if (slow < steps * 0.85) return img;
  // La mediana quita las letras gruesas y las motas; el tono del papel sigue de una celda a otra.
  const tone = blur(rank(rank(light, g, 3, "max"), g, 9, "median"), g);
  const out = new Uint8Array(data.length);
  const columns = new Float64Array(width);
  let lighter = 0;
  for (let y = 0; y < height; y += 1) {
    const fy = Math.min(g.rows - 1, Math.max(0, ((y + 0.5) * g.rows) / height - 0.5));
    const top = Math.floor(fy) * g.cols;
    const bottom = Math.min(g.rows - 1, Math.floor(fy) + 1) * g.cols;
    for (let x = 0, p = y * width; x < width; x += 1, p += 1) {
      const fx = y ? columns[x] : (columns[x] = Math.min(g.cols - 1, Math.max(0, ((x + 0.5) * g.cols) / width - 0.5)));
      const left = Math.floor(fx);
      const right = left + 1 < g.cols ? left + 1 : left;
      const wx = fx - left;
      const above = tone[top + left] * (1 - wx) + tone[top + right] * wx;
      const below = tone[bottom + left] * (1 - wx) + tone[bottom + right] * wx;
      const paper = above + (below - above) * (fy - Math.floor(fy));
      const ratio = data[p] / Math.max(1, paper);
      if (ratio > 1.15) lighter += 1;
      out[p] = Math.min(255, (ratio / 0.94) * 255); // con el grano del papel también en blanco
    }
  }
  return lighter > data.length / 1000 ? img : { width, height, data: out };
}

/** Las celdas con foto: zonas grandes de tonos medios que cambian poco a poco, unas claras y otras oscuras. */
function photos(img: Plane, g: Grid): Uint8Array | null {
  const { width, data } = img;
  const n = g.cols * g.rows;
  const soft = new Uint32Array(n);
  const dark = new Uint32Array(n);
  const light = new Uint8Array(n);
  const low = new Uint8Array(n).fill(255);
  for (let y = 0; y < g.rows * g.cell; y += 1) {
    const row = Math.floor(y / g.cell) * g.cols;
    for (let cx = 0, p = y * width; cx < g.cols; cx += 1) {
      const c = row + cx;
      for (let k = 0; k < g.cell; k += 1, p += 1) {
        const v = data[p];
        if (v > light[c]) light[c] = v;
        if (v < low[c]) low[c] = v;
        if (v <= 25) continue;
        if (v <= THRESHOLD) dark[c] += 1;
        if (v >= 235) continue;
        const across = cx || k ? Math.abs(v - data[p - 1]) : 0;
        const down = y ? Math.abs(v - data[p - width]) : 0;
        const step = across > down ? across : down;
        if (step > 0 && step <= SOFT_STEP) soft[c] += 1;
      }
    }
  }
  const area = g.cell * g.cell;
  // Las partes quemadas o negras de una foto van con ella, y lo que mide menos de tres celdas de lado no es una foto.
  let found: ArrayLike<number> = Array.from(soft, (s) => (s > area * 0.35 ? 1 : 0));
  for (const [size, pick] of [
    [5, "max"],
    [5, "min"],
    [3, "min"],
    [3, "max"],
  ] as const)
    found = rank(found, g, size, pick);

  let keep: Uint8Array | null = null;
  const seen = new Uint8Array(n);
  for (let start = 0; start < n; start += 1) {
    if (!found[start] || seen[start]) continue;
    const zone = [start];
    seen[start] = 1;
    for (let at = 0; at < zone.length; at += 1) {
      const c = zone[at];
      const x = c % g.cols;
      for (const next of [x ? c - 1 : -1, x + 1 < g.cols ? c + 1 : -1, c - g.cols, c + g.cols])
        if (next >= 0 && next < n && found[next] && !seen[next]) {
          seen[next] = 1;
          zone.push(next);
        }
    }
    // Sin las celdas con letras: las blancas sobre un fondo oscuro no son las luces de una foto.
    const calm = zone.filter((c) => light[c] - low[c] < 90).map((c) => light[c]);
    if (zone.length < 40 || calm.length < 12) continue;
    const mean = calm.reduce((a, b) => a + b) / calm.length;
    if (Math.sqrt(calm.reduce((a, b) => a + (b - mean) ** 2, 0) / calm.length) <= 18) continue;
    keep ??= new Uint8Array(n);
    for (const c of zone) keep[c] = 1;
  }
  // Las partes lisas y oscuras de al lado son de la misma imagen: con el corte quedarían negras, con un borde a escalones.
  for (let k = 0; keep && k < 8; k += 1) {
    const near = rank(keep, g, 3, "max");
    for (let c = 0; c < n; c += 1) if (near[c] && dark[c] > area * 0.2) keep[c] = 1;
  }
  return keep;
}

/** Puntos de Floyd-Steinberg en las celdas de `mask`, sobre `bits`. */
function dither(img: Plane, bits: Uint8Array, mask: Uint8Array, g: Grid): void {
  const { width, data } = img;
  const top = Math.floor(mask.indexOf(1) / g.cols) * g.cell;
  const bottom = (Math.floor(mask.lastIndexOf(1) / g.cols) + 1) * g.cell;
  let here = new Float32Array(width + 2);
  let below = new Float32Array(width + 2);
  for (let y = top; y < bottom; y += 1) {
    const row = Math.floor(y / g.cell) * g.cols;
    for (let x = 0, p = y * width; x < width; x += 1, p += 1) {
      const v = data[p] + here[x + 1];
      const out = v >= 128 ? 255 : 0;
      const error = (v - out) / 16;
      here[x + 2] += error * 7;
      below[x] += error * 3;
      below[x + 1] += error * 5;
      below[x + 2] += error;
      const cx = Math.floor(x / g.cell);
      if (cx < g.cols && mask[row + cx]) bits[p] = out;
    }
    [here, below] = [below, here.fill(0)];
  }
}

export function pageBits(page: Raster, dpi: number): Plane {
  let img = luma(page);
  const cell = Math.max(4, Math.round(dpi / CELLS_PER_INCH));
  const g: Grid = { cell, cols: Math.floor(img.width / cell), rows: Math.floor(img.height / cell) };
  const small = Math.min(img.width, img.height) < 6 * cell;
  if (!small) img = evenPaper(img, g);
  const bits = img.data.map((v) => (v > THRESHOLD ? 255 : 0));
  const mask = small ? null : photos(img, g);
  if (mask) dither(img, bits, mask, g);
  return { width: img.width, height: img.height, data: bits };
}

/** PNG de un bit por punto: el lienzo del navegador los escribe con 32, y un texto ocupaba varias veces más. */
export function encodeBits(img: Plane): Uint8Array {
  const line = Math.ceil(img.width / 8);
  const raw = new Uint8Array((line + 1) * img.height);
  for (let y = 0, p = 0; y < img.height; y += 1) {
    const start = y * (line + 1) + 1;
    for (let x = 0; x < img.width; x += 1, p += 1) if (img.data[p]) raw[start + (x >> 3)] |= 0x80 >> (x & 7);
  }
  const chunk = (type: string, body: Uint8Array) => {
    const out = new Uint8Array(12 + body.length);
    const view = new DataView(out.buffer);
    view.setUint32(0, body.length);
    out.set(
      Array.from(type, (c) => c.charCodeAt(0)),
      4,
    );
    out.set(body, 8);
    view.setUint32(8 + body.length, crc32(out.subarray(4, 8 + body.length)));
    return out;
  };
  const head = new Uint8Array(13);
  const view = new DataView(head.buffer);
  view.setUint32(0, img.width);
  view.setUint32(4, img.height);
  head[8] = 1; // un bit, en grises
  const parts = [
    Uint8Array.of(0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10),
    chunk("IHDR", head),
    chunk("IDAT", zlibSync(raw, { level: 6 })),
    chunk("IEND", new Uint8Array()),
  ];
  const out = new Uint8Array(parts.reduce((t, p) => t + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}
