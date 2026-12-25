import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { exifOrientation, extractExif } from "../src/exif";
import { isHeif } from "../src/heif";
import { quitarMetadatosFoto } from "../src/imageconvert";
import { crc32, removeMetadata } from "../src/metadata";
import { latin1, latin1Bytes, scrubGps } from "../src/metadata-bloques";
import { JPEG_GPS, PNG_GPS, WEBP_GPS } from "./images-f5.fixture";

const b64 = (s: string) => new Uint8Array(Buffer.from(s, "base64"));
const bytes = (...parts: (Uint8Array | string | number[])[]) =>
  new Uint8Array(Buffer.concat(parts.map((p) => (typeof p === "string" ? Buffer.from(p, "latin1") : Buffer.from(p)))));
const u16 = (n: number) => [n >> 8, n & 0xff];
const u32 = (n: number) => [n >>> 24, (n >> 16) & 0xff, (n >> 8) & 0xff, n & 0xff];
type Part = Uint8Array | string | number[];
function box(type: string, ...parts: Part[]): Uint8Array {
  const body = bytes(...parts);
  return bytes(u32(body.length + 8), type, body);
}

const TIFF = extractExif(b64(JPEG_GPS))!;
const XMP = latin1(
  new TextEncoder().encode(
    '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:Description exif:GPSLatitude="40,25.0N" dc:creator="Íñigo Éxito Ñu"/></x:xmpmeta>',
  ),
);
const IMAGE = "LOS-PÍXELES-DE-LA-FOTO".padEnd(64, ".");
const C2PA = [0xd8, 0xfe, 0xc3, 0xd6, 0x1b, 0x0e, 0x48, 0x3c, 0x92, 0x97, 0x58, 0x28, 0x87, 0x7e, 0xc4, 0x81];
const PLACE = box("udta", box("\xa9xyz", u16(18), u16(0x15c7), "+40.4168-003.7038/"));

/** Un HEIC como los de los móviles: foto, EXIF y XMP en `mdat`, y lo que se pida detrás. */
function heic(...after: Uint8Array[]): Uint8Array {
  const items = [
    { type: "hvc1", rest: "\0", data: bytes(IMAGE) },
    { type: "Exif", rest: "\0", data: bytes(u32(6), "Exif\0\0", TIFF) },
    { type: "mime", rest: "\0application/rdf+xml\0", data: bytes(XMP) },
  ];
  const ftyp = box("ftyp", "heic", u32(0), "mif1heic");
  const build = (start: number) => {
    let at = start;
    const iloc = items.map(({ data }, i) => {
      const row = bytes(u16(i + 1), u16(0), u16(1), u32(at), u32(data.length));
      at += data.length;
      return row;
    });
    const infe = items.map(({ type, rest }, i) => box("infe", [2, 0, 0, 0], u16(i + 1), u16(0), type, rest));
    return box(
      "meta",
      u32(0),
      box("iinf", u32(0), u16(items.length), ...infe),
      box("iloc", u32(0), [0x44, 0], u16(items.length), ...iloc),
    );
  };
  const start = ftyp.length + build(0).length + 8;
  return bytes(ftyp, build(start), box("mdat", ...items.map(({ data }) => data)), ...after);
}

describe("quitar-metadatos-foto con HEIC y AVIF (D-430)", () => {
  it("reconoce los HEIC y los AVIF por su contenido", () => {
    expect(isHeif(heic())).toBe("heic");
    expect(isHeif(bytes(box("ftyp", "avif", u32(0), "mif1avif"), box("mdat", "x".repeat(16))))).toBe("avif");
    expect(isHeif(bytes(box("ftyp", "isom", u32(0), "mp42"), box("mdat", "x".repeat(16))))).toBeNull();
  });

  it("todo: ni EXIF ni XMP, y la foto queda byte a byte en su sitio", () => {
    const src = heic();
    const { bytes: out, report } = removeMetadata(src, "heic", "todo", true);
    const text = latin1(out);
    for (const secret of ["Camara de prueba", "GPSLatitude", "creator"]) expect(text).not.toContain(secret);
    expect(out.length).toBe(src.length);
    expect(text.indexOf(IMAGE)).toBe(latin1(src).indexOf(IMAGE));
    expect(report).toMatchObject({ exif: true, gps: true, xmp: true, orientationKept: true, trailer: false });
    const tiff = text.indexOf("MM\0*", text.indexOf(IMAGE));
    expect(exifOrientation(out.subarray(tiff))).toBe(6);
    // Una segunda pasada ya no encuentra nada de nadie.
    expect(removeMetadata(out, "heic", "todo", true).report).toMatchObject({
      exif: false,
      xmp: false,
      gps: false,
      other: false,
    });
  });

  it("solo GPS: se va el lugar y quedan la cámara y el autor, con sus acentos", () => {
    const { bytes: out, report } = removeMetadata(heic(), "heic", "solo_gps", true);
    const text = Buffer.from(out).toString("utf8");
    expect(report.gps).toBe(true);
    expect(text).toContain("Camara de prueba");
    expect(text).toContain("Íñigo Éxito Ñu");
    expect(text).not.toContain("40,25.0N");
    const lat = Buffer.from([0, 0, 0, 40, 0, 0, 0, 1, 0, 0, 0, 25, 0, 0, 0, 1]);
    expect(Buffer.from(heic()).includes(lat)).toBe(true);
    expect(Buffer.from(out).includes(lat)).toBe(false);
  });

  it("se va también el vídeo de una foto en movimiento, las credenciales y lo que añada el móvil", () => {
    const video = box("mpvd", box("moov", PLACE), "fotogramas");
    const signed = box("uuid", C2PA, "c2pa.actions hecho por Alguien");
    for (const extra of [
      [video, signed],
      [signed, video],
      [signed, video, bytes([0, 0, 0, 3], "SEFT basura")],
    ]) {
      const src = heic(...extra);
      const { bytes: out, report } = removeMetadata(src, "heic", "todo", true);
      expect(out.length).toBe(heic().length);
      expect(report).toMatchObject({ credentials: true, trailer: true, gps: true });
    }
    // Delante de la imagen no se puede quitar sin moverla: se vacía.
    const plain = heic();
    const at = plain.length - box("mdat", bytes(IMAGE), u32(6), "Exif\0\0", TIFF, XMP).length;
    const before = bytes(plain.subarray(0, at), signed, plain.subarray(at));
    const cleaned = removeMetadata(before, "heic", "todo", true).bytes;
    expect(cleaned.length).toBe(before.length);
    expect(latin1(cleaned)).not.toContain("Alguien");
    // Solo el GPS: las credenciales no dicen el lugar y se quedan; el vídeo sí, y se va.
    const gps = removeMetadata(heic(signed, video), "heic", "solo_gps", true);
    expect(latin1(gps.bytes)).toContain("Alguien");
    expect(latin1(gps.bytes)).not.toContain("+40.4168");
  });

  it("una ráfaga pierde el lugar y el móvil de su vídeo sin perder las pistas", () => {
    const moov = box("moov", box("mvhd", u32(0)), box("trak", box("tkhd", u32(7)), PLACE), PLACE);
    const { bytes: out, report } = removeMetadata(heic(moov), "heic", "todo", true);
    expect(latin1(out)).not.toContain("+40.4168");
    expect(latin1(out)).toContain("tkhd");
    expect(report.gps).toBe(true);
  });

  it("no dice que está limpia si no lo está", () => {
    // El principio del EXIF dice que el TIFF empieza en otro sitio, y aun así se encuentra.
    const src = heic();
    const at = latin1(src).indexOf("Exif\0\0MM") - 4;
    src.set(u32(0), at);
    for (const mode of ["todo", "solo_gps"] as const) {
      const { bytes: out, report } = removeMetadata(src, "heic", mode, true);
      expect(report.gps).toBe(true);
      expect(Buffer.from(out).includes(Buffer.from([0, 0, 0, 40, 0, 0, 0, 1, 0, 0, 0, 25, 0, 0, 0, 1]))).toBe(false);
    }
    // Un XMP comprimido no se puede mirar: con «solo el GPS» se vacía entero.
    const packed = heic();
    const xmp = latin1(packed).indexOf("<x:xmpmeta");
    for (let i = xmp; i < packed.length; i += 1) if (packed[i] === 0x3c) packed[i] = 0x01;
    expect(latin1(removeMetadata(packed, "heic", "solo_gps", true).bytes)).not.toContain("GPSLatitude");
    // Si los datos están en otro archivo o montados con trozos de otros, no hay forma de saber si quedan.
    const lost = heic();
    const iloc = latin1(lost).indexOf("iloc") + 4;
    lost.set(u16(1), iloc + 8 + 14 + 2);
    expect(() => removeMetadata(lost, "heic", "todo", true)).toThrow(expect.objectContaining({ code: "CORRUPT_FILE" }));
  });

  it("también se van la descripción, las etiquetas y las fechas que HEIF guarda aparte", () => {
    const src = heic();
    const text = latin1(src);
    const udes = box("udes", u32(0), "es\0Mi casa\0Calle Mayor 1\0familia\0");
    const iprp = box("iprp", box("ipco", box("ispe", u32(0), u32(4), u32(4)), udes));
    const [at, end] = [text.indexOf("meta") - 4, text.indexOf("mdat") - 4];
    const meta = bytes(u32(end - at + iprp.length), src.subarray(at + 4, end), iprp);
    const wide = bytes(src.subarray(0, at), meta, src.subarray(end));
    // Las posiciones de `iloc` corren lo que ha crecido `meta`.
    const rows = latin1(wide).indexOf("iloc") + 4 + 8;
    const view = new DataView(wide.buffer, wide.byteOffset);
    for (let i = 0; i < 3; i += 1) view.setUint32(rows + 14 * i + 6, view.getUint32(rows + 14 * i + 6) + iprp.length);
    const { bytes: out, report } = removeMetadata(wide, "heic", "todo", true);
    for (const secret of ["Mi casa", "Calle Mayor", "familia", "Camara de prueba"])
      expect(latin1(out)).not.toContain(secret);
    expect(latin1(out)).toContain(IMAGE);
    expect(report).toMatchObject({ other: true, exif: true });
  });

  it("un EXIF que acaba justo tras el lugar también lo pierde", () => {
    // Hay programas que no escriben el puntero final del bloque: antes se quitaba la entrada y los datos seguían dentro.
    const entry = (tag: number, type: number, count: number, value: number) =>
      bytes(u16(tag), u16(type), u32(count), u32(value));
    const lat = bytes(u32(40), u32(1), u32(25), u32(1), u32(0), u32(1));
    const tiff = bytes("MM\0*", u32(8), u16(1), entry(0x8825, 4, 1, 50), u32(0), lat, u16(1), entry(2, 5, 3, 26));
    expect(tiff.length).toBe(50 + 14);
    expect(scrubGps(tiff, 0, tiff.length)).toBe(true);
    expect(tiff.subarray(26).every((v) => v === 0)).toBe(true);
  });

  it("un HEIC cortado se dice, no se da por limpio", () => {
    const src = heic();
    expect(() => removeMetadata(src.subarray(0, src.length - 40), "heic", "todo", true)).toThrow(
      expect.objectContaining({ code: "CORRUPT_FILE" }),
    );
  });

  it("un HEIC de verdad sale con su nombre, su tipo y una nota de lo que se ha quitado", async () => {
    const file = {
      name: "movil.heic",
      bytes: new Uint8Array(readFileSync(new URL("../../../tests/fixtures/movil.heic", import.meta.url))),
    };
    const { outputs } = await quitarMetadatosFoto(
      [file],
      { que: "todo", conservar_orientacion: true },
      { locale: "es" },
    );
    expect(outputs[0]).toMatchObject({ name: "movil-sin-metadatos.heic", mime: "image/heic" });
    expect(outputs[0].note).toMatch(/^Quitado: EXIF/);
  });
});

describe("credenciales de contenido y bloques que no se conocen (D-430)", () => {
  const chunk = (type: string, data: string) => {
    const body = bytes(type, data);
    return bytes(u32(data.length), body, u32(crc32(body)));
  };
  const png = (...extra: Uint8Array[]) => {
    const src = b64(PNG_GPS);
    return bytes(src.subarray(0, 33), ...extra, src.subarray(33));
  };

  it("PNG: se van las C2PA y los bloques privados, y lo que siga al final", () => {
    const src = bytes(
      png(chunk("caBX", "c2pa hecho por Alguien"), chunk("prVW", "vista previa")),
      "resto de la captura",
    );
    const { bytes: out, report } = removeMetadata(src, "png", "todo", true);
    for (const secret of ["Alguien", "vista previa", "resto de la captura"]) expect(latin1(out)).not.toContain(secret);
    expect(report).toMatchObject({ credentials: true, other: true, trailer: true });
    // El color y el tamaño de impresión no son datos de nadie.
    expect(latin1(removeMetadata(png(chunk("gAMA", "\0\0\xb1\x8f")), "png", "todo", true).bytes)).toContain("gAMA");
  });

  it("WebP y JPEG también, y con solo GPS caen si dicen el lugar", () => {
    const webp = b64(WEBP_GPS);
    const note = "c2pa Alguien exif:GPSLatitude ";
    const signed = bytes(webp, "C2PA", [note.length, 0, 0, 0], note);
    new DataView(signed.buffer).setUint32(4, signed.length - 8, true);
    const jpeg = b64(JPEG_GPS);
    const app11 = bytes(jpeg.subarray(0, 2), [0xff, 0xeb], u16(note.length + 4), "JP", note, jpeg.subarray(2));
    for (const [src, kind] of [
      [signed, "webp"],
      [app11, "jpg"],
    ] as const) {
      const all = removeMetadata(src, kind, "todo", true);
      expect(all.report.credentials).toBe(true);
      expect(latin1(all.bytes)).not.toContain("Alguien");
      const gps = removeMetadata(src, kind, "solo_gps", true);
      expect(latin1(gps.bytes)).not.toContain("Alguien");
      expect(latin1(gps.bytes)).toContain("Camara de prueba");
    }
  });

  it("JPEG: la miniatura del bloque JFIF se va con él", () => {
    const jpeg = b64(JPEG_GPS);
    const jfif = bytes([0xff, 0xe0], u16(19), "JFIF\0", [1, 1, 0, 0, 1, 0, 1, 1, 1], "RGB");
    const src = bytes(jpeg.subarray(0, 2), jfif, jpeg.subarray(2));
    expect(latin1(removeMetadata(src, "jpg", "todo", true).bytes)).not.toContain("RGB");
  });

  it("quitar solo el GPS no estropea los acentos del XMP", () => {
    const all = Uint8Array.from({ length: 256 }, (_, i) => i);
    expect(latin1Bytes(latin1(all))).toEqual(all);
  });
});
