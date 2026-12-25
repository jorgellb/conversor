// dividir-imagen (D-462): una foto en partes iguales, para una cuadrícula o un carrusel, o en trozos de una medida (sprites).
import {
  MIME,
  ToolError,
  derivedName,
  stem,
  withBatchZip,
  zipOutputs,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import type { Area, Size } from "./cropgeometry";
import { readGif, rewriteGif } from "./gif";
import { IMAGE_NOTES, sourceFormat, type ImageCodec, type ImageFormat } from "./imagetools";
import { isAnimated, sniffImage } from "./sniff";
import { splitCount, splitCuts, type SplitGrid } from "./splitgeometry";

export interface DividirImagenOptions extends SplitGrid {
  formato: "mismo" | ImageFormat;
  calidad: number;
}

/** Más partes que estas es, casi siempre, una medida mal puesta. */
const MOST_PARTS = 1000;
/** Hasta aquí se ofrecen sueltas además de en el ZIP: en el móvil es lo que se quiere para publicarlas. */
const LOOSE_PARTS = 12;

/** Las partes, de izquierda a derecha y de arriba abajo, con lo que se añade al nombre: «-fila-columna» o, en tira, «-número». */
export function splitParts(image: Size, o: SplitGrid): (Area & { suffix: string })[] {
  const cuts = splitCuts(image, o);
  const count = splitCount(cuts);
  if (count < 2) throw new ToolError("INVALID_OPTIONS", "split_one");
  if (count > MOST_PARTS) throw new ToolError("LIMIT_EXCEEDED", `split_many:${count}>${MOST_PARTS}`);
  const [cols, rows] = [cuts.xs.length - 1, cuts.ys.length - 1];
  const digits = (n: number, of: number) => String(n + 1).padStart(String(of).length, "0");
  return Array.from({ length: count }, (_, i) => {
    const [row, col] = [Math.floor(i / cols), i % cols];
    return {
      x: cuts.xs[col],
      y: cuts.ys[row],
      width: cuts.xs[col + 1] - cuts.xs[col],
      height: cuts.ys[row + 1] - cuts.ys[row],
      suffix: Math.min(cols, rows) === 1 ? `-${digits(i, count)}` : `-${digits(row, rows)}-${digits(col, cols)}`,
    };
  });
}

export async function dividirImagen(
  files: InFile[],
  o: DividirImagenOptions,
  codec: ImageCodec,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  const t = IMAGE_NOTES[locale];
  const parts: OutFile[] = [];
  const notes: string[] = [];
  for (const [i, file] of files.entries()) {
    const add = (suffix: string, format: ImageFormat | "gif", bytes: Uint8Array) =>
      parts.push({ name: derivedName(file.name, suffix, format), bytes, mime: MIME[format] });
    const step = (done: number) => progress?.((i + done) / files.length);
    if (o.formato === "mismo" && sniffImage(file.bytes) === "gif") {
      const cuts = splitParts(readGif(file.bytes), o);
      for (const [n, { suffix, ...crop }] of cuts.entries()) {
        const bytes = await rewriteGif(file.bytes, {
          quality: 100,
          crop,
          progress: (done) => step((n + done) / cuts.length),
        });
        add(suffix, "gif", bytes);
      }
    } else {
      const format = o.formato === "mismo" ? sourceFormat(file) : o.formato;
      if (isAnimated(file.bytes)) notes.push(t.firstFrame(file.name));
      const img = await codec.decode(file);
      try {
        const cuts = splitParts(img, o);
        for (const [n, { suffix, ...crop }] of cuts.entries()) {
          const bytes = await codec.encode(img, {
            width: crop.width,
            height: crop.height,
            crop,
            format,
            quality: o.calidad / 100,
            background: format === "jpg" ? "#FFFFFF" : undefined,
          });
          add(suffix, format, bytes);
          step((n + 1) / cuts.length);
        }
      } finally {
        codec.close?.(img);
      }
    }
  }
  const zipName = files.length === 1 ? `${stem(files[0].name)}-partes.zip` : "imagenes-divididas.zip";
  return { outputs: parts.length > LOOSE_PARTS ? [zipOutputs(parts, zipName)] : withBatchZip(parts, zipName), notes };
}
