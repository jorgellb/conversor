// ajustar-imagen (D-457): brillo, contraste, color y blanco y negro en fotos y GIF animados.
import {
  MIME,
  ToolError,
  derivedName,
  withBatchZip,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { frames, readGif, rewriteGif } from "./gif";
import { IMAGE_NOTES, sourceFormat, type ImageCodec, type ImageFormat } from "./imagetools";
import { checkPixels, type Rgba } from "./rasters";
import { isAnimated, sniffImage } from "./sniff";

export interface Look {
  efecto: "ninguno" | "blanco-negro" | "sepia" | "negativo";
  /** De -100 a 100; 0, como está. */
  brillo: number;
  contraste: number;
  saturacion: number;
}

export interface AjustarImagenOptions extends Look {
  automatico: boolean;
  formato: "mismo" | ImageFormat;
  calidad: number;
}

/** Lo más oscuro y lo más claro de una foto, para estirarla de negro a blanco. */
export type Levels = [low: number, high: number];

const luma = (r: number, g: number, b: number) => 0.299 * r + 0.587 * g + 0.114 * b;

/** Cuántos píxeles se dejan fuera por cada lado al medir los niveles: un reflejo o un píxel muerto no cuentan. */
const OUTLIERS = 0.005;
/** Una foto casi lisa (niebla, un papel en blanco) no se estira más que esto: saldría solo el ruido. */
const LEAST_RANGE = 64;

export function count(pixels: Uint8ClampedArray, into = new Uint32Array(256)): Uint32Array {
  for (let i = 0; i < pixels.length; i += 4)
    if (pixels[i + 3] >= 128) into[Math.round(luma(pixels[i], pixels[i + 1], pixels[i + 2]))] += 1;
  return into;
}

export function levelsOf(histogram: Uint32Array): Levels {
  const total = histogram.reduce((a, b) => a + b, 0);
  if (!total) return [0, 255];
  const edge = (from: number, step: number) => {
    let at = from;
    for (let seen = histogram[at]; seen <= total * OUTLIERS && at + step >= 0 && at + step < 256; seen += histogram[at])
      at += step;
    return at;
  };
  let [low, high] = [edge(0, 1), edge(255, -1)];
  const lack = LEAST_RANGE - (high - low);
  if (lack > 0) {
    low = Math.max(0, low - Math.ceil(lack / 2));
    high = Math.min(255, low + LEAST_RANGE);
    low = high - LEAST_RANGE;
  }
  return [low, high];
}

/** Niveles, brillo y contraste, valor a valor. El brillo es una curva: aclara las sombras sin quemar lo que ya es blanco. */
export function curve(o: Pick<Look, "brillo" | "contraste">, [low, high]: Levels = [0, 255]): Float32Array {
  const gamma = 2 ** (-o.brillo / 60);
  const slope = o.contraste >= 0 ? 1 + o.contraste / 50 : 1 + o.contraste / 110;
  return Float32Array.from({ length: 256 }, (_, v) => {
    const level = Math.min(1, Math.max(0, (v - low) / (high - low)));
    return Math.min(255, Math.max(0, ((level ** gamma - 0.5) * slope + 0.5) * 255));
  });
}

/** Cambia los píxeles ahí mismo; la transparencia no se toca. */
export function adjust(pixels: Uint8ClampedArray, o: Look, levels?: Levels): void {
  const table = curve(o, levels);
  const color = o.efecto === "blanco-negro" || o.efecto === "sepia" ? 0 : 1 + o.saturacion / 100;
  for (let i = 0; i < pixels.length; i += 4) {
    if (!pixels[i + 3]) continue;
    let [r, g, b] = [table[pixels[i]], table[pixels[i + 1]], table[pixels[i + 2]]];
    if (color !== 1) {
      const gray = luma(r, g, b);
      [r, g, b] = [gray + (r - gray) * color, gray + (g - gray) * color, gray + (b - gray) * color];
    }
    if (o.efecto === "sepia") [r, g, b] = [r * 1.07 + 8, g * 0.95 + 2, b * 0.74];
    else if (o.efecto === "negativo") [r, g, b] = [255 - r, 255 - g, 255 - b];
    pixels[i] = r;
    pixels[i + 1] = g;
    pixels[i + 2] = b;
  }
}

export async function ajustarImagen(
  files: InFile[],
  o: AjustarImagenOptions,
  codec: ImageCodec,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  if (!o.automatico && o.efecto === "ninguno" && !o.brillo && !o.contraste && !o.saturacion)
    throw new ToolError("INVALID_OPTIONS", "adjust_none");
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  for (const [i, file] of files.entries()) {
    if (o.formato === "mismo" && sniffImage(file.bytes) === "gif") {
      const gif = readGif(file.bytes);
      const whole = { width: gif.width, height: gif.height };
      checkPixels(whole.width, whole.height);
      // Los mismos niveles para todos los fotogramas: si no, la animación parpadearía.
      let levels: Levels | undefined;
      if (o.automatico) {
        const seen = new Uint32Array(256);
        for (const f of frames(file.bytes, gif)) count(new Uint8ClampedArray(f.pixels.buffer), seen);
        levels = levelsOf(seen);
      }
      const bytes = await rewriteGif(file.bytes, {
        quality: 100,
        hide: { zones: [{ x: 0, y: 0, ...whole }], paint: (frame) => adjust(frame.data, o, levels) },
        progress: (done) => progress?.((i + done) / files.length),
      });
      outputs.push({ name: derivedName(file.name, "-ajustada", "gif"), bytes, mime: MIME.gif });
    } else {
      const format = o.formato === "mismo" ? sourceFormat(file) : o.formato;
      if (isAnimated(file.bytes)) notes.push(IMAGE_NOTES[locale].firstFrame(file.name));
      const pixels = await decoded(codec, file, format === "jpg" ? "#FFFFFF" : undefined);
      adjust(pixels.data, o, o.automatico ? levelsOf(count(pixels.data)) : undefined);
      const img = await codec.fromRgba!(pixels);
      try {
        const { width, height } = pixels;
        const bytes = await codec.encode(img, { width, height, format, quality: o.calidad / 100 });
        outputs.push({ name: derivedName(file.name, "-ajustada", format), bytes, mime: MIME[format] });
      } finally {
        codec.close?.(img);
      }
    }
    progress?.((i + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "imagenes-ajustadas.zip"), notes };
}

async function decoded(codec: ImageCodec, file: InFile, background?: string): Promise<Rgba> {
  const img = await codec.decode(file);
  try {
    checkPixels(img.width, img.height);
    return await codec.rgba!(img, { width: img.width, height: img.height, background });
  } finally {
    codec.close?.(img);
  }
}
