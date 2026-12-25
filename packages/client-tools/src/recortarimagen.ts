// recortar-imagen (D-447): se queda con un trozo de cada foto, sin cambiarle el tamaño. El recuadro se elige sobre la imagen
// (ImageCropPicker) o se escribe en píxeles; con una proporción fija, el alto sale del ancho.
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
import { cropArea, type Area, type CropRegion, type Size } from "./cropgeometry";
import { readGif, rewriteGif } from "./gif";
import { IMAGE_NOTES, sourceFormat, type ImageCodec, type ImageFormat } from "./imagetools";
import { isAnimated, sniffImage } from "./sniff";

export interface RecortarImagenOptions extends CropRegion {
  formato: "mismo" | ImageFormat;
  calidad: number;
}

const whole = (a: Area, image: Size) => a.width === image.width && a.height === image.height;

export async function recortarImagen(
  files: InFile[],
  o: RecortarImagenOptions,
  codec: ImageCodec,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  const t = IMAGE_NOTES[locale];
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  let first: Size | undefined;
  const area = (image: Size, name: string): Area => {
    const reference = (first ??= { width: image.width, height: image.height });
    const cut = cropArea(image, o, reference);
    if (whole(cut, image)) {
      // Con una sola foto, falta elegir el trozo; entre varias, la que ya tenía esa proporción sale entera.
      if (files.length === 1) throw new ToolError("INVALID_OPTIONS", "crop_whole");
      notes.push(t.cropWhole(name));
    } else if (image.width !== reference.width || image.height !== reference.height) notes.push(t.cropScaled(name));
    return cut;
  };
  for (const [i, file] of files.entries()) {
    if (o.formato === "mismo" && sniffImage(file.bytes) === "gif") {
      const cut = area(readGif(file.bytes), file.name);
      const bytes = await rewriteGif(file.bytes, {
        quality: 100,
        crop: cut,
        progress: (done) => progress?.((i + done) / files.length),
      });
      outputs.push({ name: derivedName(file.name, "-recortada", "gif"), bytes, mime: MIME.gif });
    } else {
      const format = o.formato === "mismo" ? sourceFormat(file) : o.formato;
      if (isAnimated(file.bytes)) notes.push(t.firstFrame(file.name));
      const img = await codec.decode(file);
      try {
        const cut = area(img, file.name);
        const bytes = await codec.encode(img, {
          width: cut.width,
          height: cut.height,
          crop: cut,
          format,
          quality: o.calidad / 100,
          background: format === "jpg" ? "#FFFFFF" : undefined,
        });
        outputs.push({ name: derivedName(file.name, "-recortada", format), bytes, mime: MIME[format] });
      } finally {
        codec.close?.(img);
      }
    }
    progress?.((i + 1) / files.length);
  }
  return { outputs: withBatchZip(outputs, "imagenes-recortadas.zip"), notes };
}
