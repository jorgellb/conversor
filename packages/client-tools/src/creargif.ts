// crear-gif (D-472): varias fotos en un GIF animado, en el orden de la lista, con un fundido entre ellas si se quiere.
import { MIME, ToolError, type InFile, type Progress, type ToolResult } from "./common";
import type { Size } from "./cropgeometry";
import { CLEAR, solid, writeGif } from "./gif";
import { IMAGE_NOTES, type Decoded, type ImageCodec } from "./imagetools";
import { isAnimated } from "./sniff";

export interface CrearGifOptions {
  segundos: number;
  tamano: "320" | "480" | "640" | "800" | "1080" | "original";
  ajuste: "entera" | "recortar";
  fondo: "color" | "transparente";
  color_fondo: string;
  transicion: "ninguna" | "fundido";
  ida_vuelta: boolean;
  repetir: boolean;
}

/** Centésimas de cada paso del fundido, y cuántas dura como mucho entero. */
const STEP = 7;
const FADE = 35;
/** Los pasos se ven un momento: con menos calidad no se nota, y el GIF pesa mucho menos. */
const FADE_QUALITY = 70;

/** La medida de la primera foto, con el lado largo del tamaño pedido; no se agranda. */
export function gifSize(first: Size, tamano: CrearGifOptions["tamano"]): Size {
  const longest = Math.max(first.width, first.height);
  const k = tamano === "original" ? 1 : Math.min(1, Number(tamano) / longest);
  return { width: Math.max(1, Math.round(first.width * k)), height: Math.max(1, Math.round(first.height * k)) };
}

/** Qué foto toca y cuánto dura; `mix` pasa de una a la siguiente. */
export type Shot = { from: number; to: number; mix: number; delay: number };

export function gifPlan(
  count: number,
  o: Pick<CrearGifOptions, "segundos" | "transicion" | "ida_vuelta" | "repetir">,
): Shot[] {
  const order = Array.from({ length: count }, (_, i) => i);
  if (o.ida_vuelta) for (let i = count - 2; i > 0; i -= 1) order.push(i);
  const total = Math.max(2, Math.round(o.segundos * 100));
  // El fundido sale de la duración de cada foto: con muy poca, no queda sitio para él.
  const steps = o.transicion === "fundido" ? Math.floor(Math.min(FADE, total / 2) / STEP) : 0;
  return order.flatMap((from, n) => {
    const last = n === order.length - 1;
    // Sin repetición, la última se queda puesta: no hay a qué fundir.
    if (!steps || (last && !o.repetir)) return [{ from, to: from, mix: 0, delay: total }];
    const to = order[(n + 1) % order.length];
    return [
      { from, to: from, mix: 0, delay: total - steps * STEP },
      ...Array.from({ length: steps }, (_, i) => ({ from, to, mix: (i + 1) / (steps + 1), delay: STEP })),
    ];
  });
}

function mixed(a: Uint32Array, b: Uint32Array, k: number): Uint32Array {
  const out = new Uint32Array(a.length);
  for (let i = 0; i < a.length; i += 1) {
    const [x, y] = [a[i], b[i]];
    // El GIF no tiene medias transparencias: donde una falta, se ve la que más pesa.
    if (x === y || x === CLEAR || y === CLEAR) out[i] = k < 0.5 ? x : y;
    else {
      const part = (shift: number) => Math.round(((x >> shift) & 255) * (1 - k) + ((y >> shift) & 255) * k) << shift;
      out[i] = (0xff000000 | part(16) | part(8) | part(0)) >>> 0;
    }
  }
  return out;
}

export async function crearGif(
  files: InFile[],
  o: CrearGifOptions,
  codec: ImageCodec,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  if (files.length < 2) throw new ToolError("INVALID_OPTIONS", "gif_one");
  const notes = files.filter((f) => isAnimated(f.bytes)).map((f) => IMAGE_NOTES[locale].firstFrame(f.name));
  let first: Decoded | null = await codec.decode(files[0]);
  const size = gifSize(first, o.tamano);
  const background = o.fondo === "color" ? o.color_fondo : undefined;
  // Con el fundido hacen falta dos a la vez; con más, cien fotos no cabrían en la memoria de un móvil.
  const kept = new Map<number, Uint32Array>();
  const picture = async (i: number): Promise<Uint32Array> => {
    let pixels = kept.get(i);
    if (!pixels) {
      const img = i === 0 && first ? first : await codec.decode(files[i]);
      if (i === 0) first = null;
      const fit = o.ajuste === "recortar" ? "cover" : "contain";
      pixels = solid((await codec.rgba!(img, { ...size, fit, background })).data);
      codec.close?.(img);
    }
    kept.delete(i);
    kept.set(i, pixels);
    if (kept.size > 2) kept.delete(kept.keys().next().value!);
    return pixels;
  };
  const plan = gifPlan(files.length, o);
  let at = 0;
  const next = async () => {
    const shot = plan[at];
    if (!shot) return null;
    at += 1;
    const from = await picture(shot.from);
    if (!shot.mix) return { pixels: from, delay: shot.delay };
    return { pixels: mixed(from, await picture(shot.to), shot.mix), delay: shot.delay, quality: FADE_QUALITY };
  };
  const film = { ...size, loops: o.repetir ? 0 : null, count: plan.length, next };
  const bytes = await writeGif(film, { quality: 100, dither: true, progress });
  const seconds = plan.reduce((n, s) => n + s.delay, 0) / 100;
  notes.unshift(IMAGE_NOTES[locale].gifMade(files.length, size, seconds.toLocaleString(locale)));
  return { outputs: [{ name: locale === "en" ? "animation.gif" : "animacion.gif", bytes, mime: MIME.gif }], notes };
}
