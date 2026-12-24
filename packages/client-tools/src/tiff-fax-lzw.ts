// Fax (CCITT de grupo 3 y 4) y LZW para los TIFF (D-418). Los de UTIF no terminaban nunca, o tardaban minutos, con datos
// dañados, y el de fax recorría la línea entera por cada bit: una foto tramada a 300 ppp eran muchos segundos.
import UTIF from "utif2";

import { ToolError } from "./common";

const damaged = () => new ToolError("CORRUPT_FILE", "TIFF");

/** Los códigos de tramo, de UTIF: por color, el texto de bits y su longitud. Se pasan a una tabla de 13 bits: longitud × 16 + bits. */
const LENGTHS = (UTIF as unknown as { decode: { _lens: [Record<string, number>, Record<string, number>] } }).decode
  ._lens;
const RUNS = LENGTHS.map((codes) => {
  const table = new Uint16Array(8192);
  for (const [bits, run] of Object.entries(codes)) {
    const from = Number.parseInt(bits, 2) << (13 - bits.length);
    table.fill(run * 16 + bits.length, from, from + (1 << (13 - bits.length)));
  }
  return table;
});
const [PASS, HORIZONTAL] = [10, 11];
/** Modos de dos dimensiones, con 7 bits: (modo + 8) × 8 + bits. De -3 a 3, vertical con ese desplazamiento. */
const MODES = new Uint8Array(128);
for (const [bits, mode] of [
  ["1", 0],
  ["011", 1],
  ["010", -1],
  ["000011", 2],
  ["000010", -2],
  ["0000011", 3],
  ["0000010", -3],
  ["0001", PASS],
  ["001", HORIZONTAL],
] as const) {
  const from = Number.parseInt(bits, 2) << (7 - bits.length);
  MODES.fill((mode + 8) * 8 + bits.length, from, from + (1 << (7 - bits.length)));
}

/**
 * `kind`: 2 (Huffman, cada línea en un byte nuevo), 3 (grupo 3; `mixed` si alterna líneas de una y de dos dimensiones) o 4
 * (grupo 4). Escribe un 1 por punto negro. Con un código imposible, el grupo 3 sigue en la siguiente marca de línea; en el
 * grupo 4 cada línea depende de la anterior y no se puede seguir.
 */
export function fax(
  data: Uint8Array,
  out: Uint8Array,
  to: number,
  width: number,
  height: number,
  kind: number,
  mixed: boolean,
): void {
  const end = data.length * 8;
  let at = 0;
  const peek = (n: number) => {
    const i = at >> 3;
    const four = ((data[i] ?? 0) << 24) | ((data[i + 1] ?? 0) << 16) | ((data[i + 2] ?? 0) << 8) | (data[i + 3] ?? 0);
    return (four << (at & 7)) >>> (32 - n); // hasta 24 bits
  };
  const run = (colour: number) => {
    for (let total = 0; ;) {
      const found = RUNS[colour][peek(13)];
      if (!found) return -1;
      at += found & 15;
      total += found >> 4;
      if (found >> 4 < 64) return total;
      if (total > width) return -1;
    }
  };
  // Los puntos donde cambia el color, empezando por el primero negro; al final, el ancho repetido.
  let before = new Uint32Array(width + 6).fill(width);
  let line = new Uint32Array(width + 6);
  let count = 0;
  const flat = () => {
    count = 0;
    for (let [x, colour] = [0, 0]; x < width; colour ^= 1) {
      const n = run(colour);
      if (n < 0 || x + n > width) return false;
      x += n;
      line[count++] = x;
      if (count > width + 1) return false;
    }
    return true;
  };
  const against = () => {
    count = 0;
    let [a0, colour, k] = [-1, 0, 0];
    while (a0 < width) {
      const found = MODES[peek(7)];
      if (!found || count > width) return false;
      at += found & 7;
      const mode = (found >> 3) - 8;
      // b1: el primer cambio de la línea de arriba, a la derecha de a0, hacia el color contrario.
      while (k > 0 && before[k - 1] > a0) k -= 1;
      while (before[k] <= a0 && before[k] < width) k += 1;
      if ((k & 1) !== colour) k += 1;
      if (mode === PASS) a0 = before[k + 1];
      else if (mode === HORIZONTAL) {
        const first = run(colour);
        const second = first < 0 ? -1 : run(colour ^ 1);
        const x = Math.max(a0, 0) + first;
        if (second < 0 || x + second > width) return false;
        line[count++] = x;
        line[count++] = x + second;
        a0 = x + second;
      } else {
        const a1 = before[k] + mode;
        if (a1 < Math.max(a0, 0) || a1 > width) return false;
        line[count++] = a1;
        a0 = a1;
        colour ^= 1;
      }
    }
    return true;
  };
  const stride = Math.ceil(width / 8);
  const paint = (y: number) => {
    const from = (to + y * stride) * 8;
    for (let k = 0; k < count; k += 2) {
      const stop = from + (k + 1 < count ? line[k + 1] : width);
      for (let bit = from + line[k]; bit < stop;) {
        if (bit & 7 || stop - bit < 8) {
          out[bit >> 3] |= 128 >> (bit & 7);
          bit += 1;
        } else {
          out[bit >> 3] = 255;
          bit += 8;
        }
      }
    }
  };
  /** Avanza hasta la siguiente marca de línea (once ceros o más y un uno) y la pasa, o se queda delante. */
  const mark = (pass: boolean) => {
    for (let zeros = 0; at < end; at += 1) {
      if (!peek(1)) zeros += 1;
      else if (zeros < 11) zeros = 0;
      else {
        at += pass ? 1 : -11;
        return true;
      }
    }
    return false;
  };

  const rows = Math.min(height, Math.floor((out.length - to) / stride));
  let good = 0;
  let broken = false;
  let y = 0;
  for (; y < rows && at < end; y += 1) {
    let single = kind !== 4;
    if (kind === 3) {
      let marks = 0;
      while (at < end && !peek(11) && mark(true)) {
        marks += 1;
        if (mixed) single = Boolean(peek(1));
        if (mixed) at += 1;
      }
      if (at >= end || (y && marks > 1)) break; // varias seguidas: fin de la página
    } else if (kind === 4 && peek(12) === 1) break; // fin de los datos
    const ok = single ? flat() : against();
    if (ok) good += 1;
    else if (kind === 4) {
      broken = true;
      break;
    } else if (count & 1) count -= 1;
    line.fill(width, count, count + 4);
    paint(y);
    [before, line] = [line, before];
    if (kind === 2) at = (at + 7) & ~7;
    if (!ok && !(kind === 3 && mark(false))) {
      broken = true;
      break;
    }
  }
  // Lo que queda se vería en blanco: solo vale si es el final de la hoja.
  if (!good || good < (broken ? rows : y) * 0.9) throw damaged();
}

/** LZW de TIFF. Cada entrada del diccionario es un trozo de lo ya escrito: dónde empieza y cuánto mide. */
export function lzw(data: Uint8Array, out: Uint8Array, to: number): void {
  const [CLEAR, END] = [256, 257];
  const start = new Uint32Array(4097);
  const size = new Uint32Array(4097);
  let [next, bits, at, last, lastSize] = [258, 9, 0, 0, 0];
  const end = data.length * 8;
  while (at + bits <= end && to < out.length) {
    const i = at >> 3;
    const window = (data[i] << 16) | ((data[i + 1] ?? 0) << 8) | (data[i + 2] ?? 0);
    const code = (window >> (24 - bits - (at & 7))) & ((1 << bits) - 1);
    at += bits;
    if (code === END) return;
    if (code === CLEAR) {
      [next, bits, lastSize] = [258, 9, 0];
      continue;
    }
    if (lastSize && next < 4096) {
      start[next] = last;
      size[next] = lastSize + 1; // con la primera letra de lo que se escribe ahora
      next += 1;
    }
    if (code >= next) throw damaged();
    last = to;
    if (code < CLEAR) {
      out[to++] = code;
      lastSize = 1;
    } else {
      const from = start[code];
      lastSize = size[code];
      for (let k = 0; k < lastSize; k += 1) out[to++] = out[from + k];
    }
    if (next + 1 >= 1 << bits && bits < 12) bits += 1;
  }
}
