// censurar-imagen (D-449): tapa caras, matrículas o datos de una foto. Lo tapado no queda en el archivo: se escriben otros
// píxeles encima y la foto sale sin los metadatos, que pueden llevar una miniatura con todo a la vista.
import { MIME, ToolError, derivedName, type InFile, type Progress, type ToolResult } from "./common";
import { readGif, rewriteGif } from "./gif";
import { hidePixels, parseZones, zoneInside, type HideStyle, type Zone } from "./hidezones";
import { IMAGE_NOTES, sourceFormat, type DrawTarget, type ImageCodec, type ImageFormat } from "./imagetools";
import { checkPixels, parseHex } from "./rasters";
import { isAnimated, sniffImage } from "./sniff";

export interface CensurarImagenOptions {
  zonas: string;
  estilo: HideStyle;
  color: string;
  formato: "mismo" | ImageFormat;
  calidad: number;
}

export async function censurarImagen(
  files: InFile[],
  o: CensurarImagenOptions,
  codec: ImageCodec,
  progress?: Progress,
  locale: "es" | "en" = "es",
): Promise<ToolResult> {
  const [file] = files;
  const t = IMAGE_NOTES[locale];
  const asked = parseZones(o.zonas);
  if (!asked) throw new ToolError("INVALID_OPTIONS", "zones_format");
  const color = parseHex(o.color);
  const zonesOf = (image: { width: number; height: number }): Zone[] => {
    const zones = asked.map((z) => zoneInside(z, image)).filter((z) => z !== null);
    if (!zones.length) throw new ToolError("INVALID_OPTIONS", "zones_none");
    return zones;
  };
  const notes = o.estilo === "tapar" ? [] : [t.hideSafer];

  if (o.formato === "mismo" && sniffImage(file.bytes) === "gif") {
    const gif = readGif(file.bytes);
    const zones = zonesOf(gif);
    notes.unshift(t.hidden(zones.length));
    const bytes = await rewriteGif(file.bytes, {
      quality: 100,
      hide: { zones, paint: (px) => hidePixels(px, o.estilo, color) },
      progress,
    });
    return { outputs: [{ name: derivedName(file.name, "-censurada", "gif"), bytes, mime: MIME.gif }], notes };
  }

  const format = o.formato === "mismo" ? sourceFormat(file) : o.formato;
  if (isAnimated(file.bytes)) notes.push(t.firstFrame(file.name));
  const img = await codec.decode(file);
  try {
    const zones = zonesOf(img);
    notes.unshift(t.hidden(zones.length));
    const background = format === "jpg" ? "#FFFFFF" : undefined;
    // Solo se leen los píxeles de las zonas: una foto de 200 megapíxeles no cabe entera en la memoria de una pestaña.
    const patches: NonNullable<DrawTarget["patches"]> = [];
    for (const zone of zones) {
      checkPixels(zone.width, zone.height);
      const pixels = await codec.rgba!(img, { width: zone.width, height: zone.height, crop: zone, background });
      hidePixels(pixels, o.estilo, color);
      patches.push({ x: zone.x, y: zone.y, pixels });
    }
    progress?.(0.5);
    const bytes = await codec.encode(img, {
      width: img.width,
      height: img.height,
      patches,
      format,
      quality: o.calidad / 100,
      background,
    });
    progress?.(1);
    return { outputs: [{ name: derivedName(file.name, "-censurada", format), bytes, mime: MIME[format] }], notes };
  } finally {
    codec.close?.(img);
  }
}
