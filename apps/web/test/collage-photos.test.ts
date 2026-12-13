// crear-collage y crear-tarjeta (D-349): una foto con más píxeles de los que admite el worker se rechaza al elegirla,
// por la cabecera, sin decodificarla en la página.
import { DECODE_MAX_PIXELS } from "@conversor/client-tools/inputs";
import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import en from "../messages/en.json";
import es from "../messages/es.json";
import { checkPhotoPixels, PHOTO_MAX_PIXELS, photoProblem } from "../src/lib/collage-photos";
import type { ErrorTranslator } from "../src/lib/error-text";

/** Cabecera PNG (firma e IHDR) con el tamaño que se quiera: basta para `imageSize`. */
function pngHeader(width: number, height: number): Blob {
  const b = new Uint8Array(33);
  b.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0, 0, 0, 13, 0x49, 0x48, 0x44, 0x52]);
  const view = new DataView(b.buffer);
  view.setUint32(16, width);
  view.setUint32(20, height);
  b.set([8, 6, 0, 0, 0], 24);
  return new Blob([b], { type: "image/png" });
}

/** JPEG con un APP1 grande delante del SOF0, como el EXIF de un móvil. */
function jpegHeader(width: number, height: number, exifBytes = 60_000): Blob {
  const app1 = new Uint8Array(4 + exifBytes);
  app1.set([0xff, 0xe1, ((exifBytes + 2) >> 8) & 0xff, (exifBytes + 2) & 0xff]);
  const sof = new Uint8Array([0xff, 0xc0, 0, 17, 8, height >> 8, height & 0xff, width >> 8, width & 0xff, 3]);
  return new Blob([new Uint8Array([0xff, 0xd8]), app1, sof, new Uint8Array(20)], { type: "image/jpeg" });
}

const translator = (messages: typeof es) =>
  createTranslator({ locale: "es", messages, namespace: "errors" }) as unknown as ErrorTranslator;

describe("tamaño de las fotos del collage y de la tarjeta", () => {
  it("el límite es el mismo con el que el worker las decodifica al exportar", () => {
    expect(PHOTO_MAX_PIXELS).toBe(DECODE_MAX_PIXELS);
  });

  it("una de 20 000 × 20 000 se rechaza con sus megapíxeles y el máximo", async () => {
    await expect(checkPhotoPixels(pngHeader(20_000, 20_000))).rejects.toMatchObject({
      code: "LIMIT_EXCEEDED",
      message: "image_pixels:400>100",
    });
    await expect(checkPhotoPixels(jpegHeader(15_000, 10_000))).rejects.toMatchObject({
      message: "image_pixels:150>100",
    });
  });

  it("una foto normal, una de 100 MP justos o una sin cabecera conocida pasan (la decodifica el navegador)", async () => {
    await expect(checkPhotoPixels(pngHeader(4000, 3000))).resolves.toBeUndefined();
    await expect(checkPhotoPixels(pngHeader(10_000, 10_000))).resolves.toBeUndefined();
    await expect(checkPhotoPixels(jpegHeader(4032, 3024))).resolves.toBeUndefined();
    await expect(checkPhotoPixels(new Blob(["no es una imagen"]))).resolves.toBeUndefined();
  });

  it("el aviso dice qué foto y por qué; lo que no se puede leer sigue diciendo eso", async () => {
    const err = await checkPhotoPixels(pngHeader(20_000, 20_000)).catch((e: unknown) => e);
    expect(photoProblem(err, "gigante.png", "no se lee", translator(es))).toBe(
      "gigante.png: La imagen tiene 400 megapíxeles y aquí se admiten 100: redúcela antes con «Redimensionar imagen».",
    );
    expect(photoProblem(err, "big.png", "unreadable", translator(en as typeof es))).toContain(
      "big.png: The image has 400 megapixels and 100 are allowed here",
    );
    expect(photoProblem(new DOMException("x", "InvalidStateError"), "rota.jpg", "no se lee", translator(es))).toBe(
      "no se lee",
    );
  });
});
