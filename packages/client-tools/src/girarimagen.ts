// girar-imagen (D-453): gira y voltea fotos y GIF animados, todas igual, sin tocar sus píxeles.
import {
  MIME,
  ToolError,
  derivedName,
  extOf,
  withBatchZip,
  type InFile,
  type OutFile,
  type Progress,
  type ToolResult,
} from "./common";
import { exifOrientation, extractExif } from "./exif";
import { rewriteGif } from "./gif";
import { IMAGE_NOTES, sourceFormat, type ImageCodec, type ImageFormat } from "./imagetools";
import { isAnimated, sniffImage } from "./sniff";
import { isStill, turnedSize, type Flip, type Turn } from "./turn";

export interface GirarImagenOptions {
  giro: "0" | "90" | "180" | "270";
  voltear: Flip;
  formato: "mismo" | ImageFormat;
  calidad: number;
}

export async function girarImagen(
  files: InFile[],
  o: GirarImagenOptions,
  codec: ImageCodec,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  const turn: Turn = { giro: Number(o.giro) as Turn["giro"], voltear: o.voltear };
  // Sin girar nada, aún sirve para una foto que solo se ve derecha donde se lee la nota de la cámara (la orientación EXIF).
  const noted = (f: InFile) => exifOrientation(extractExif(f.bytes)) > 1;
  if (isStill(turn) && !files.some(noted)) throw new ToolError("INVALID_OPTIONS", "turn_none");
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  for (const [i, file] of files.entries()) {
    if (isStill(turn) && o.formato === "mismo" && !noted(file)) {
      outputs.push({ name: file.name, bytes: file.bytes, mime: MIME[extOf(file.name)] });
    } else if (o.formato === "mismo" && sniffImage(file.bytes) === "gif") {
      const bytes = await rewriteGif(file.bytes, {
        quality: 100,
        turn,
        progress: (done) => progress?.((i + done) / files.length),
      });
      outputs.push({ name: derivedName(file.name, "-girada", "gif"), bytes, mime: MIME.gif });
    } else {
      const format = o.formato === "mismo" ? sourceFormat(file) : o.formato;
      if (isAnimated(file.bytes)) notes.push(IMAGE_NOTES[locale].firstFrame(file.name));
      const img = await codec.decode(file);
      try {
        const bytes = await codec.encode(img, {
          ...turnedSize(img, turn),
          turn,
          format,
          quality: o.calidad / 100,
          background: format === "jpg" ? "#FFFFFF" : undefined,
        });
        outputs.push({ name: derivedName(file.name, "-girada", format), bytes, mime: MIME[format] });
      } finally {
        codec.close?.(img);
      }
    }
    progress?.((i + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "imagenes-giradas.zip"), notes };
}
