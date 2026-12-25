// marca-de-agua-imagen (D-456): un texto o un logo sobre fotos y GIF animados, en una esquina o repetido por toda la foto.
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
import { readGif, rewriteGif } from "./gif";
import { IMAGE_NOTES, sourceFormat, type DrawTarget, type ImageCodec, type ImageFormat } from "./imagetools";
import type { FontKind, FontLoader } from "./pdfutil";
import { placeMark, type MarkPlace, type Size } from "./photomark";
import { checkPixels, parseHex, rgba, type Rgba } from "./rasters";
import { isAnimated, sniffImage } from "./sniff";

export interface MarcaImagenOptions extends MarkPlace {
  tipo: "texto" | "imagen";
  texto: string;
  /** Nombre del archivo que es el logo, entre los que se dan. */
  logo: string;
  color: string;
  contorno: boolean;
  opacidad: number;
  fuente: FontKind;
  formato: "mismo" | ImageFormat;
  calidad: number;
}

type Mark = NonNullable<DrawTarget["mark"]>;
/** La marca para cada foto: se escribe a su tamaño, no se estira una sola. */
interface Stamp {
  shape: Size;
  draw(size: Size): Promise<Rgba>;
}

/** Grosor del contorno, en emes: la mitad queda por fuera de la letra. */
const OUTLINE = 0.1;
/** Con qué tamaño se mide el texto antes de saber el definitivo. */
const TRIAL_PX = 160;
/** Letra más grande que se pinta: con más, el lienzo del navegador puede no abrirse. */
const MOST_PX = 3000;

async function textStamp(o: MarcaImagenOptions, fonts?: FontLoader): Promise<Stamp> {
  const text = o.texto.trim();
  if (!text) throw new ToolError("INVALID_OPTIONS", "mark_text");
  const painter = fonts?.painter;
  if (!painter) throw new ToolError("INTERNAL", "Este navegador no escribe en un lienzo dentro de un worker");
  const face = { kind: o.fuente, style: "bold" } as const;
  // Sin la Noto (null), el navegador escribe con la letra genérica del equipo.
  const font = await fonts(o.fuente, "bold");
  if (font) await painter.load(face, font);
  const [r, g, b] = parseHex(o.color);
  const around = 0.299 * r + 0.587 * g + 0.114 * b > 140 ? "#000000" : "#FFFFFF";
  const paint = (px: number) => {
    const ink = painter.paint(text, face, px, o.color, o.contorno ? { color: around, width: OUTLINE } : undefined);
    if (!ink) throw new ToolError("INVALID_OPTIONS", "mark_text");
    return rgba(ink.width, ink.height, ink.data);
  };
  const trial = paint(TRIAL_PX);
  return {
    shape: { width: trial.width, height: trial.height },
    draw: async (size) => paint(Math.min(MOST_PX, Math.max(1, (TRIAL_PX * size.width) / trial.width))),
  };
}

export async function marcaImagen(
  files: InFile[],
  o: MarcaImagenOptions,
  codec: ImageCodec,
  fonts?: FontLoader,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  const logoAt = o.tipo === "imagen" && o.logo ? files.findLastIndex((f) => f.name === o.logo) : -1;
  const photos = files.filter((_, i) => i !== logoAt);
  if (o.tipo === "imagen" && (logoAt < 0 || !photos.length)) throw new ToolError("INVALID_OPTIONS", "mark_logo");
  const logo = logoAt < 0 ? null : await codec.decode(files[logoAt]);
  try {
    const stamp: Stamp = logo
      ? {
          shape: logo,
          draw: (size) => {
            const [width, height] = [Math.max(1, Math.round(size.width)), Math.max(1, Math.round(size.height))];
            checkPixels(width, height);
            return codec.rgba!(logo, { width, height });
          },
        }
      : await textStamp(o, fonts);
    const markFor = async (photo: Size): Promise<Mark> => {
      const { at, ...size } = placeMark(photo, stamp.shape, o);
      return { pixels: await stamp.draw(size), ...size, at, angle: o.angulo, opacity: o.opacidad };
    };
    const outputs: OutFile[] = [];
    const notes: string[] = [];
    for (const [i, file] of photos.entries()) {
      if (o.formato === "mismo" && sniffImage(file.bytes) === "gif") {
        const gif = readGif(file.bytes);
        const whole = { width: gif.width, height: gif.height };
        checkPixels(whole.width, whole.height);
        const empty = await codec.fromRgba!(rgba(whole.width, whole.height));
        const layer = await codec.rgba!(empty, { ...whole, mark: await markFor(whole) });
        codec.close?.(empty);
        const bytes = await rewriteGif(file.bytes, {
          quality: 100,
          hide: { zones: [{ x: 0, y: 0, ...whole }], paint: (frame) => lay(layer, frame, o.opacidad) },
          progress: (done) => progress?.((i + done) / photos.length),
        });
        outputs.push({ name: derivedName(file.name, "-marca", "gif"), bytes, mime: MIME.gif });
      } else {
        const format = o.formato === "mismo" ? sourceFormat(file) : o.formato;
        if (isAnimated(file.bytes)) notes.push(IMAGE_NOTES[locale].firstFrame(file.name));
        const img = await codec.decode(file);
        try {
          const bytes = await codec.encode(img, {
            width: img.width,
            height: img.height,
            mark: await markFor(img),
            format,
            quality: o.calidad / 100,
            background: format === "jpg" ? "#FFFFFF" : undefined,
          });
          outputs.push({ name: derivedName(file.name, "-marca", format), bytes, mime: MIME[format] });
        } finally {
          codec.close?.(img);
        }
      }
      progress?.((i + 1) / photos.length);
    }
    return { outputs: withBatchZip(outputs, "imagenes-con-marca.zip"), notes };
  } finally {
    if (logo) codec.close?.(logo);
  }
}

/** Pone la capa sobre un fotograma. Un GIF no tiene medias transparencias: donde no hay fondo, la marca va entera o no va. */
export function lay(layer: Rgba, frame: Rgba, opacity: number): void {
  const [over, under] = [layer.data, frame.data];
  for (let i = 0; i < under.length; i += 4) {
    const a = over[i + 3] / 255;
    if (!a) continue;
    if (under[i + 3] < 128) {
      if (a < opacity / 2) continue;
      for (let c = 0; c < 3; c += 1) under[i + c] = over[i + c];
      under[i + 3] = 255;
    } else for (let c = 0; c < 3; c += 1) under[i + c] = Math.round(over[i + c] * a + under[i + c] * (1 - a));
  }
}
