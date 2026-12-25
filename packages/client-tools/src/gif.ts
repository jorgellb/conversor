// GIF animado: comprimir y cambiar de tamaño sin perder la animación (D-433). El navegador solo da el primer fotograma y no hay
// códec que lo escriba bien, así que se lee, se compone y se vuelve a escribir aquí.
//
// De dónde sale el ahorro, de menos a más visible:
// - los fotogramas repetidos se juntan en uno que dura más, y de cada uno se guarda solo lo que cambia respecto a lo que ya se ve;
// - lo que cambia tan poco que no se nota se da por igual (compara con lo que se ve, así que el error no se acumula);
// - el LZW acepta un color casi igual si así alarga la repetición, como hace `gifsicle --lossy`;
// - con calidad baja, menos colores.
// En una zona lisa no se aproxima nada: una mota se ve mucho más ahí que en una foto.
/// <reference path="./gifenc.d.ts" />
import { quantize } from "gifenc";

import { ToolError } from "./common";
import { megapixels, type Rgba } from "./rasters";
import { turnPixels, turnedSize, type Turn } from "./turn";

const OPAQUE = 0xff000000;
export const CLEAR = 0;
/** Píxeles de todos los fotogramas juntos: más serían muchos minutos con la pestaña trabajando. */
const MAX_WORK = 1_000_000_000;
/** Píxeles de un fotograma: hay varios a la vez en memoria, a cuatro bytes por píxel. */
const MAX_FRAME = 25_000_000;
/** Colores de más que se quitan juntando los más parecidos; con más, se calcula una paleta nueva. */
const FEW_EXTRA = 8;

interface Block {
  x: number;
  y: number;
  width: number;
  height: number;
  interlaced: boolean;
  /** Centésimas de segundo. */
  delay: number;
  disposal: number;
  transparent: number;
  colors: Uint32Array;
  /** Dónde empieza el LZW. */
  at: number;
}

export interface Gif {
  width: number;
  height: number;
  /** Veces que se repite (0, sin fin); `null` si no lo dice, que es una sola. */
  loops: number | null;
  blocks: Block[];
}

function colorTable(b: Uint8Array, at: number, size: number): Uint32Array {
  const colors = new Uint32Array(size);
  for (let i = 0; i < size; i += 1) {
    const o = at + i * 3;
    colors[i] = (OPAQUE | ((b[o + 2] ?? 0) << 16) | ((b[o + 1] ?? 0) << 8) | (b[o] ?? 0)) >>> 0;
  }
  return colors;
}

export function readGif(b: Uint8Array): Gif {
  const word = (o: number) => (b[o] ?? 0) | ((b[o + 1] ?? 0) << 8);
  if (b.length < 13 || b[0] !== 0x47 || b[1] !== 0x49 || b[2] !== 0x46) throw new ToolError("CORRUPT_FILE", "GIF");
  const gif: Gif = { width: word(6), height: word(8), loops: null, blocks: [] };
  let at = 13;
  let common: Uint32Array = new Uint32Array(0);
  if (b[10] & 0x80) {
    common = colorTable(b, at, 2 << (b[10] & 7));
    at += common.length * 3;
  }
  let control = { delay: 0, disposal: 0, transparent: -1 };
  const skip = () => {
    while (at < b.length && b[at]) at += b[at] + 1;
    at += 1;
  };
  while (at < b.length && b[at] !== 0x3b) {
    const kind = b[at];
    if (kind === 0x21) {
      const label = b[at + 1];
      if (label === 0xf9) {
        const flags = b[at + 3];
        control = { delay: word(at + 4), disposal: (flags >> 2) & 7, transparent: flags & 1 ? b[at + 6] : -1 };
      } else if (label === 0xff && b[at + 14] === 3 && b[at + 15] === 1) {
        const app = String.fromCharCode(...b.subarray(at + 3, at + 14));
        if (app === "NETSCAPE2.0" || app === "ANIMEXTS1.0") gif.loops = word(at + 16);
      }
      at += 2;
      skip();
    } else if (kind === 0x2c) {
      const flags = b[at + 9] ?? 0;
      const block = {
        x: word(at + 1),
        y: word(at + 3),
        width: word(at + 5),
        height: word(at + 7),
        interlaced: Boolean(flags & 0x40),
        ...control,
        colors: common,
        at: 0,
      };
      at += 10;
      if (flags & 0x80) {
        block.colors = colorTable(b, at, 2 << (flags & 7));
        at += block.colors.length * 3;
      }
      block.at = at;
      at += 1;
      skip();
      control = { delay: 0, disposal: 0, transparent: -1 };
      if (block.width && block.height) gif.blocks.push(block);
    } else break; // basura detrás del último fotograma: los navegadores también paran aquí
  }
  const first = gif.blocks[0];
  if (!first) throw new ToolError("CORRUPT_FILE", "GIF sin imagen");
  gif.width = Math.max(gif.width, first.x + first.width);
  gif.height = Math.max(gif.height, first.y + first.height);
  return gif;
}

/** Descomprime un fotograma en `out` y dice cuántos píxeles ha dado: uno cortado se queda a medias, como en el navegador. */
function unpack(b: Uint8Array, start: number, out: Uint8Array): number {
  let at = start;
  const least = b[at] ?? 0;
  at += 1;
  if (least < 1 || least > 11) return 0;
  const prefix = new Uint16Array(4096);
  const suffix = new Uint8Array(4096);
  const stack = new Uint8Array(4097);
  const clear = 1 << least;
  for (let i = 0; i < clear && i < 4096; i += 1) suffix[i] = i;
  let next = clear + 2;
  let bits = least + 1;
  let previous = -1;
  let first = 0;
  let held = 0;
  let count = 0;
  let left = 0;
  let done = 0;
  while (done < out.length) {
    while (count < bits) {
      if (left === 0) {
        left = b[at] ?? 0;
        at += 1;
        if (left === 0) return done;
      }
      held |= (b[at] ?? 0) << count;
      at += 1;
      left -= 1;
      count += 8;
      if (at > b.length) return done;
    }
    const code = held & ((1 << bits) - 1);
    held >>>= bits;
    count -= bits;
    if (code === clear) {
      next = clear + 2;
      bits = least + 1;
      previous = -1;
      continue;
    }
    if (code === clear + 1) return done;
    let walk = code;
    let depth = 0;
    if (previous < 0) {
      if (code > clear) return done;
    } else if (code >= next) {
      if (code > next) return done;
      stack[depth] = first;
      depth += 1;
      walk = previous;
    }
    while (walk > clear) {
      stack[depth] = suffix[walk];
      depth += 1;
      walk = prefix[walk];
    }
    first = suffix[walk];
    stack[depth] = first;
    depth += 1;
    while (depth > 0 && done < out.length) {
      depth -= 1;
      out[done] = stack[depth];
      done += 1;
    }
    if (previous >= 0 && next < 4096) {
      prefix[next] = previous;
      suffix[next] = first;
      next += 1;
      if (next === 1 << bits && bits < 12) bits += 1;
    }
    previous = code;
  }
  return done;
}

/** Lo que se ve en cada fotograma, ya compuesto. El búfer se reutiliza: hay que copiarlo antes de pedir el siguiente. */
export function* frames(b: Uint8Array, gif: Gif): Generator<{ pixels: Uint32Array; delay: number }> {
  const { width, height } = gif;
  const screen = new Uint32Array(width * height);
  for (const block of gif.blocks) {
    const before = block.disposal === 3 ? screen.slice() : null;
    const index = new Uint8Array(block.width * block.height);
    const total = unpack(b, block.at, index);
    const right = Math.min(block.width, width - block.x);
    let row = 0;
    const passes = block.interlaced
      ? [
          [0, 8],
          [4, 8],
          [2, 4],
          [1, 2],
        ]
      : [[0, 1]];
    for (const [from, step] of passes)
      for (let y = from; y < block.height; y += step, row += 1) {
        if (block.y + y >= height) continue;
        const to = (block.y + y) * width + block.x;
        const source = row * block.width;
        for (let x = 0; x < right && source + x < total; x += 1) {
          const color = index[source + x];
          if (color !== block.transparent) screen[to + x] = block.colors[color] ?? OPAQUE;
        }
      }
    yield { pixels: screen, delay: block.delay };
    if (before) screen.set(before);
    else if (block.disposal === 2)
      for (let y = block.y; y < Math.min(height, block.y + block.height); y += 1)
        screen.fill(CLEAR, y * width + block.x, y * width + block.x + right);
  }
}

class Bytes {
  private data = new Uint8Array(1 << 16);
  length = 0;

  push(...values: number[]): void {
    this.room(values.length);
    this.data.set(values, this.length);
    this.length += values.length;
  }

  add(values: Uint8Array): void {
    this.room(values.length);
    this.data.set(values, this.length);
    this.length += values.length;
  }

  /** Cambia un número de 16 bits ya escrito. */
  patch(at: number, value: number): void {
    this.data[at] = value & 255;
    this.data[at + 1] = value >> 8;
  }

  private room(more: number): void {
    if (this.length + more <= this.data.length) return;
    const bigger = new Uint8Array(Math.max(this.data.length * 2, this.length + more));
    bigger.set(this.data.subarray(0, this.length));
    this.data = bigger;
  }

  done(): Uint8Array {
    return this.data.slice(0, this.length);
  }
}

/** Distancia entre dos colores al cuadrado, con el peso que tiene cada uno para la vista (la media de los tres es 1). */
function apart(a: number, b: number): number {
  const red = (a & 255) - (b & 255);
  const green = ((a >> 8) & 255) - ((b >> 8) & 255);
  const blue = ((a >> 16) & 255) - ((b >> 16) & 255);
  return 0.9 * red * red + 1.5 * green * green + 0.6 * blue * blue;
}

const children = new Uint16Array(4096 * 256);

/** Los colores de la paleta que valen por cada uno: él mismo y los que están a menos de `near`. */
function alike(colors: Uint32Array, transparent: number, near: number): Uint8Array[] {
  return Array.from(colors, (color, i) => {
    if (i === transparent) return Uint8Array.of();
    const found = [i];
    if (near > 0)
      for (let j = 0; j < colors.length; j += 1)
        if (j !== i && j !== transparent && apart(color, colors[j]) <= near) found.push(j);
    return Uint8Array.from(found);
  });
}

/** Marcas de cada píxel: ya se ve lo que toca, y está en una zona lisa. */
const FREE = 1;
const FLAT = 2;

/**
 * LZW que en cada paso busca la repetición más larga entre todo lo que se vería igual: el color de `index`, los parecidos (`alike`)
 * y, donde ya se ve lo que toca (`FREE`), el transparente. Deja en `index` lo que ha escrito.
 */
function pack(index: Uint8Array, marks: Uint8Array, like: Uint8Array[], transparent: number, out: Bytes): void {
  const least = Math.max(2, 32 - Math.clz32(like.length - 1));
  const clear = 1 << least;
  const parent = new Uint16Array(4096);
  const ending = new Uint8Array(4096);
  for (let i = 0; i < like.length; i += 1) ending[i] = i;
  const nodes = new Uint16Array(4096);
  const depths = new Uint32Array(4096);
  const block = new Uint8Array(256);
  let filled = 0;
  let held = 0;
  let count = 0;
  let bits = least + 1;
  let next = clear + 2;
  const byte = (value: number) => {
    filled += 1;
    block[filled] = value;
    if (filled === 255) {
      block[0] = 255;
      out.add(block);
      filled = 0;
    }
  };
  const emit = (code: number) => {
    held |= code << count;
    count += bits;
    while (count >= 8) {
      byte(held & 255);
      held >>>= 8;
      count -= 8;
    }
  };
  out.push(least);
  children.fill(0);
  emit(clear);
  const total = index.length;
  let symbol = marks[0] & FREE ? transparent : index[0];
  let at = 0;
  while (at < total) {
    // La repetición más larga que empieza por `symbol`.
    let node = symbol;
    let length = 1;
    let waiting = 1;
    nodes[0] = symbol;
    depths[0] = 1;
    while (waiting) {
      waiting -= 1;
      const here = nodes[waiting];
      const depth = depths[waiting];
      if (depth > length) {
        length = depth;
        node = here;
      }
      const i = at + depth;
      if (i >= total) continue;
      const near = like[index[i]];
      for (let k = marks[i] & FLAT ? Math.min(0, near.length - 1) : near.length - 1; k >= 0; k -= 1) {
        const child = children[(here << 8) | near[k]];
        if (child) {
          nodes[waiting] = child;
          depths[waiting] = depth + 1;
          waiting += 1;
        }
      }
      if (marks[i] & FREE) {
        const child = children[(here << 8) | transparent];
        if (child) {
          nodes[waiting] = child;
          depths[waiting] = depth + 1;
          waiting += 1;
        }
      }
    }
    emit(node);
    for (let i = at + length - 1, code = node; i > at; i -= 1, code = parent[code]) index[i] = ending[code];
    index[at] = symbol;
    const lastSymbol = index[at + length - 1];
    at += length;
    if (at >= total) break;
    const wanted = index[at];
    symbol = marks[at] & FREE && (lastSymbol === transparent || lastSymbol !== wanted) ? transparent : wanted;
    children[(node << 8) | symbol] = next;
    parent[next] = node;
    ending[next] = symbol;
    if (next === 1 << bits) bits += 1;
    next += 1;
    if (next === 4096) {
      emit(clear);
      children.fill(0);
      next = clear + 2;
      bits = least + 1;
    }
  }
  emit(clear + 1);
  if (count) byte(held & 255);
  if (filled) {
    block[0] = filled;
    out.add(block.subarray(0, filled + 1));
  }
  out.push(0);
}

interface Palette {
  /** Los colores y, el último, el hueco del transparente. */
  colors: Uint32Array;
  exact: Map<number, number>;
  /** El más parecido a cada color, por sus 16 bits altos. */
  nearest: Int16Array;
  like: Uint8Array[];
}

function palette(list: ArrayLike<number>, near: number): Palette {
  const colors = new Uint32Array(list.length + 1);
  const exact = new Map<number, number>();
  for (let i = 0; i < list.length; i += 1) {
    colors[i] = list[i];
    exact.set(colors[i], i);
  }
  return { colors, exact, nearest: new Int16Array(65536).fill(-1), like: alike(colors, list.length, near) };
}

function closest(p: Palette, color: number): number {
  const same = p.exact.get(color);
  if (same !== undefined) return same;
  const key = ((color & 0xf8) << 8) | ((color >> 5) & 0x7e0) | ((color >> 19) & 0x1f);
  let found = p.nearest[key];
  if (found < 0) {
    let best = Infinity;
    for (let i = 0; i < p.colors.length - 1; i += 1) {
      const far = apart(color, p.colors[i]);
      if (far < best) {
        best = far;
        found = i;
      }
    }
    p.nearest[key] = found;
  }
  return found;
}

export interface GifOptions {
  /** 1–100; con 100 no se pierde nada que se vea. */
  quality: number;
  size?: { width: number; height: number };
  /** Solo este trozo, con sus colores tal cual (recortar-imagen); con él, `size` no cuenta. */
  crop?: { x: number; y: number; width: number; height: number };
  /** Girado o volteado, con sus colores tal cual (girar-imagen). */
  turn?: Turn;
  /** Zonas que cambian en todos los fotogramas (censurar-imagen, marca-de-agua-imagen): `paint` cambia sus píxeles. */
  hide?: { zones: { x: number; y: number; width: number; height: number }[]; paint: (zone: Rgba) => void };
  /** Cambia de tamaño lo que se ve en un fotograma. */
  resize?: (frame: Rgba, size: { width: number; height: number }) => Promise<Rgba>;
  progress?: (done: number) => void;
}

export function solid(pixels: Uint8ClampedArray | Uint8Array): Uint32Array {
  const out = new Uint32Array(pixels.length / 4);
  for (let i = 0; i < out.length; i += 1) {
    const o = i * 4;
    if (pixels[o + 3] >= 128) out[i] = (OPAQUE | (pixels[o + 2] << 16) | (pixels[o + 1] << 8) | pixels[o]) >>> 0;
  }
  return out;
}

function cut(
  pixels: Uint32Array,
  from: number,
  c: { x: number; y: number; width: number; height: number },
): Uint32Array {
  const out = new Uint32Array(c.width * c.height);
  for (let y = 0; y < c.height; y += 1) {
    const start = (c.y + y) * from + c.x;
    out.set(pixels.subarray(start, start + c.width), y * c.width);
  }
  return out;
}

function hidden(pixels: Uint32Array, width: number, hide: NonNullable<GifOptions["hide"]>): Uint32Array {
  const out = pixels.slice();
  for (const zone of hide.zones) {
    const data = new Uint8ClampedArray(cut(pixels, width, zone).buffer);
    hide.paint({ width: zone.width, height: zone.height, data });
    const covered = solid(data);
    for (let y = 0; y < zone.height; y += 1)
      out.set(covered.subarray(y * zone.width, (y + 1) * zone.width), (zone.y + y) * width + zone.x);
  }
  return out;
}

/** `quality`, si se ve tan poco rato que basta con menos: la de un paso de un fundido. */
type Frame = { pixels: Uint32Array; delay: number; quality?: number };

/** Los fotogramas de un GIF por escribir, uno detrás de otro. */
export interface Film {
  width: number;
  height: number;
  /** Veces que se repite (0, sin fin); `null`, una sola. */
  loops: number | null;
  count: number;
  next: () => Promise<Frame | null>;
}

function checkFilm(w: number, h: number, count: number): void {
  if (w * h > MAX_FRAME) throw new ToolError("LIMIT_EXCEEDED", `image_pixels:${megapixels(w, h, MAX_FRAME)}`);
  if (w * h * count > MAX_WORK) throw new ToolError("LIMIT_EXCEEDED", "gif_work");
}

/** Lo que se pierde con cada calidad: hasta dónde vale un color parecido, hasta dónde es el mismo y cuántos caben. */
function levels(quality: number): { near: number; same: number; most: number } {
  const loss = (100 - Math.min(100, Math.max(1, quality))) / 100;
  return {
    near: (90 * loss) ** 2,
    same: (40 * loss) ** 2,
    most: quality >= 60 ? 255 : quality >= 40 ? 127 : quality >= 20 ? 63 : 31,
  };
}

/** Vuelve a escribir un GIF con su animación, a otro tamaño o solo un trozo si se pide. */
export async function rewriteGif(bytes: Uint8Array, o: GifOptions): Promise<Uint8Array> {
  const gif = readGif(bytes);
  const { width, height } = o.turn ? turnedSize(gif, o.turn) : (o.crop ?? o.size ?? gif);
  checkFilm(gif.width, gif.height, gif.blocks.length);
  checkFilm(width, height, gif.blocks.length);
  const { near, most } = levels(o.quality);
  const resized = !o.crop && !o.turn && (width !== gif.width || height !== gif.height);
  // Si todos los colores del GIF caben en una paleta, con esa basta.
  let common: Palette | null = null;
  if (!resized && !o.hide) {
    const all = new Set<number>();
    for (const { colors, transparent } of gif.blocks)
      if (all.size <= most) colors.forEach((color, i) => i !== transparent && all.add(color));
    if (all.size <= most) common = palette([...all], near);
  }

  const source = frames(bytes, gif);
  const next = async (): Promise<Frame | null> => {
    const { value, done: over } = source.next();
    if (over || !value) return null;
    if (o.crop) return { pixels: cut(value.pixels, gif.width, o.crop), delay: value.delay };
    if (o.turn) return { pixels: turnPixels(value.pixels, gif, o.turn), delay: value.delay };
    if (o.hide) return { pixels: hidden(value.pixels, gif.width, o.hide), delay: value.delay };
    if (!resized) return { pixels: value.pixels.slice(), delay: value.delay };
    const rgba = new Uint8ClampedArray(value.pixels.slice().buffer);
    const smaller = await o.resize!({ data: rgba, width: gif.width, height: gif.height }, { width, height });
    return { pixels: solid(smaller.data), delay: value.delay };
  };
  const film = { width, height, loops: gif.loops, count: gif.blocks.length, next };
  return writeGif(film, { quality: o.quality, progress: o.progress, common, allowed: resized ? 40 : 0 });
}

interface WriteOptions {
  quality: number;
  progress?: (done: number) => void;
  /** Paleta que ya se sabe que vale para todos. */
  common?: Palette | null;
  /** Error medio con el que un fotograma se queda con la paleta común en lugar de llevar la suya. */
  allowed?: number;
  /** Reparte el error de cada color entre los de al lado: sin eso, un cielo o una cara salen a franjas (crear-gif). */
  dither?: boolean;
}

/** Escribe un GIF: de cada fotograma, solo lo que cambia. */
export async function writeGif(film: Film, o: WriteOptions): Promise<Uint8Array> {
  const { width, height, count } = film;
  checkFilm(width, height, count);
  const whole = levels(o.quality);
  const out = new Bytes();
  const shown = new Uint32Array(width * height); // lo que enseña el resultado
  let before: Uint32Array = new Uint32Array(width * height); // lo que enseñaba el original en el fotograma anterior
  const loose = new Uint8Array(width * height); // dónde se ha escrito un color parecido y no el suyo
  let common = o.common ?? null;
  let last = { delayAt: -1, delay: 0 };
  let done = 0;
  const take = async () => {
    const frame = await film.next();
    if (frame) done += 1;
    return frame;
  };
  const head = (p: Palette) => {
    const depth = Math.max(1, 32 - Math.clz32(p.colors.length - 1));
    return { depth, table: rgb(p.colors, 1 << depth) };
  };
  const start = (p: Palette) => {
    const { depth, table } = head(p);
    out.add(new TextEncoder().encode("GIF89a"));
    out.push(width & 255, width >> 8, height & 255, height >> 8, 0xf0 | (depth - 1), 0, 0);
    out.add(table);
    if (film.loops !== null && count > 1)
      out.add(
        new Uint8Array([
          0x21,
          0xff,
          11,
          ...new TextEncoder().encode("NETSCAPE2.0"),
          3,
          1,
          film.loops & 255,
          film.loops >> 8,
          0,
        ]),
      );
  };
  if (common) start(common);

  let now = await take();
  while (now) {
    const after = await take();
    const { near, same, most } = now.quality ? levels(now.quality) : whole;
    // Lo que se vuelve transparente solo se puede borrar al acabar el fotograma anterior.
    let wipes = false;
    if (after) for (let i = 0; i < shown.length && !wipes; i += 1) wipes = now.pixels[i] !== 0 && after.pixels[i] === 0;
    let [left, top, right, bottom] = [width, height, -1, -1];
    const grow = (x: number, y: number) => {
      if (x < left) left = x;
      if (x > right) right = x;
      if (y < top) top = y;
      if (y > bottom) bottom = y;
    };
    const seen = new Set<number>();
    const changed = new Uint8Array(shown.length);
    const even = new Uint8Array(shown.length);
    let recent = 0;
    for (let y = 0, i = 0; y < height; y += 1)
      for (let x = 0; x < width; x += 1, i += 1) {
        const color = now.pixels[i];
        if (color === CLEAR) continue;
        if (wipes) grow(x, y); // el recuadro que se borra tiene que cubrirlo todo
        const flat =
          Number(x > 0 && color === now.pixels[i - 1]) +
            Number(x < width - 1 && color === now.pixels[i + 1]) +
            Number(y > 0 && color === now.pixels[i - width]) +
            Number(y < height - 1 && color === now.pixels[i + width]) >=
          2;
        if (flat) even[i] = 1;
        // Igual, casi igual, o quieto en el original: el color que ya se dio por bueno no se vuelve a escribir, salvo una mota que
        // ha quedado en una zona lisa.
        if (shown[i] !== CLEAR && (color === shown[i] || (color === before[i] && !(flat && loose[i])))) continue;
        if (shown[i] !== CLEAR && apart(color, shown[i]) <= (flat ? Math.min(same, 9) : same)) continue;
        changed[i] = 1;
        if (!wipes) grow(x, y);
        if (color !== recent) {
          recent = color;
          if (seen.size <= 70_000) seen.add(color);
        }
      }
    if (right < 0 && last.delayAt >= 0 && !wipes) {
      // Igual que el anterior: se alarga ese. Sin duración, o con una centésima, los navegadores esperan diez.
      const total = (last.delay < 2 ? 10 : last.delay) + (now.delay < 2 ? 10 : now.delay);
      if (total <= 65_535) {
        out.patch(last.delayAt, total);
        last.delay = total;
        before = now.pixels;
        now = after;
        o.progress?.(Math.min(1, done / count));
        continue;
      }
    }
    if (right < 0) [left, top, right, bottom] = [0, 0, 0, 0];
    let mine: Palette | null = null;
    if (common && fits(common, seen, o.allowed ?? 0)) mine = common;
    if (!mine) mine = palette(fewer(seen, now.pixels, changed, most), near);
    if (!common) {
      common = mine;
      start(mine);
    }
    const hole = mine.colors.length - 1;
    const [w, h] = [right - left + 1, bottom - top + 1];
    const index = new Uint8Array(w * h).fill(hole);
    const marks = new Uint8Array(w * h);
    for (let y = 0; y < h; y += 1)
      for (let x = 0; x < w; x += 1) {
        const i = (top + y) * width + left + x;
        if (even[i]) marks[y * w + x] = FLAT;
        if (changed[i]) index[y * w + x] = closest(mine, now.pixels[i]);
        else {
          // Donde ya se ve lo que toca se puede escribir también ese color, si con eso la repetición sigue; uno parecido no, que
          // de fotograma en fotograma se iría alejando.
          marks[y * w + x] = FREE | FLAT;
          if (shown[i] !== CLEAR) index[y * w + x] = mine.exact.get(shown[i]) ?? hole;
        }
      }
    if (o.dither && !now.quality && [...seen].some((color) => !mine!.exact.has(color)))
      spread(now.pixels, width, { left, top, w, h }, changed, mine, index);
    out.push(0x21, 0xf9, 4, ((wipes ? 2 : 1) << 2) | 1);
    last = { delayAt: out.length, delay: now.delay };
    out.push(now.delay & 255, now.delay >> 8, hole, 0, 0x2c);
    out.push(left & 255, left >> 8, top & 255, top >> 8, w & 255, w >> 8, h & 255, h >> 8);
    if (mine === common) out.push(0);
    else {
      const { depth, table } = head(mine);
      out.push(0x80 | (depth - 1));
      out.add(table);
    }
    const wanted = index.slice();
    pack(index, marks, mine.like, hole, out);
    before = now.pixels;
    if (wipes) shown.fill(CLEAR);
    else
      for (let y = 0; y < h; y += 1)
        for (let x = 0; x < w; x += 1) {
          const color = index[y * w + x];
          if (color === hole || marks[y * w + x] & FREE) continue;
          shown[(top + y) * width + left + x] = mine.colors[color];
          loose[(top + y) * width + left + x] = Number(color !== wanted[y * w + x]);
        }
    o.progress?.(Math.min(1, done / count));
    now = after;
  }
  out.push(0x3b);
  return out.done();
}

/** Floyd-Steinberg en los píxeles que cambian: lo que un color se pasa o se queda corto lo compensan los siguientes. */
function spread(
  pixels: Uint32Array,
  width: number,
  area: { left: number; top: number; w: number; h: number },
  changed: Uint8Array,
  p: Palette,
  index: Uint8Array,
): void {
  const { left, top, w, h } = area;
  let row = new Float32Array((w + 2) * 3);
  let below = new Float32Array((w + 2) * 3);
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      const i = (top + y) * width + left + x;
      if (!changed[i]) continue;
      const at = (x + 1) * 3;
      let wanted = OPAQUE;
      for (let c = 0; c < 3; c += 1) {
        const value = Math.min(255, Math.max(0, Math.round(((pixels[i] >> (c * 8)) & 255) + row[at + c])));
        wanted |= value << (c * 8);
      }
      wanted >>>= 0;
      const found = closest(p, wanted);
      index[y * w + x] = found;
      for (let c = 0; c < 3; c += 1) {
        const error = ((wanted >> (c * 8)) & 255) - ((p.colors[found] >> (c * 8)) & 255);
        row[at + 3 + c] += (error * 7) / 16;
        below[at - 3 + c] += (error * 3) / 16;
        below[at + c] += (error * 5) / 16;
        below[at + 3 + c] += error / 16;
      }
    }
    [row, below] = [below, row];
    below.fill(0);
  }
}

function rgb(colors: Uint32Array, size: number): Uint8Array {
  const table = new Uint8Array(size * 3);
  colors.forEach((c, i) => table.set([c & 255, (c >> 8) & 255, (c >> 16) & 255], i * 3));
  return table;
}

/** Si esos colores se pueden escribir con la paleta común: todos, o con un error medio menor que `allowed`. */
function fits(p: Palette, colors: Set<number>, allowed: number): boolean {
  let error = 0;
  for (const color of colors) {
    if (p.exact.has(color)) continue;
    if (!allowed) return false;
    error += apart(color, p.colors[closest(p, color)]);
  }
  return error <= allowed * colors.size;
}

/** Los colores de lo que cambia, si caben, o los `most` que mejor lo representan. */
function fewer(seen: Set<number>, pixels: Uint32Array, changed: Uint8Array, most: number): number[] {
  if (seen.size <= most + FEW_EXTRA) {
    // Un fotograma de 256 colores justos no se recalcula entero para hacer sitio al transparente: se quita el que menos se nota.
    const colors = [...seen];
    while (colors.length > most) {
      let [best, drop] = [Infinity, 0];
      for (let i = 1; i < colors.length; i += 1)
        for (let j = 0; j < i; j += 1) {
          const far = apart(colors[i], colors[j]);
          if (far < best) [best, drop] = [far, i];
        }
      colors.splice(drop, 1);
    }
    return colors;
  }
  const used = pixels.filter((_, i) => changed[i]);
  const found = quantize(new Uint8Array(used.buffer), most, { format: "rgb565" });
  return found.map(([r, g, b]) => (OPAQUE | (b << 16) | (g << 8) | r) >>> 0);
}

/** El mismo GIF sin comentarios ni metadatos (los programas de edición guardan ahí su historial). */
export function cleanGif(b: Uint8Array): Uint8Array {
  const out = new Bytes();
  let at = 13 + (b[10] & 0x80 ? 3 * (2 << (b[10] & 7)) : 0);
  out.add(b.subarray(0, at));
  const end = (from: number) => {
    let o = from;
    while (o < b.length && b[o]) o += b[o] + 1;
    return o + 1;
  };
  while (at < b.length && b[at] !== 0x3b) {
    let to: number;
    let keep = true;
    if (b[at] === 0x21) {
      to = end(at + 2);
      keep =
        b[at + 1] === 0xf9 ||
        (b[at + 1] === 0xff && /^(NETSCAPE|ANIMEXTS)/.test(String.fromCharCode(...b.subarray(at + 3, at + 11))));
    } else if (b[at] === 0x2c) to = end(at + 11 + (b[at + 9] & 0x80 ? 3 * (2 << (b[at + 9] & 7)) : 0));
    else break;
    if (keep) out.add(b.subarray(at, to));
    at = to;
  }
  out.push(0x3b);
  return out.done();
}
