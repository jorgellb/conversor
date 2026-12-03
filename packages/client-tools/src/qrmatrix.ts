// Matriz del QR de generar-codigo-qr con qrcode-generator (D-294): el modo Byte en UTF-8 y el Kanji en Shift_JIS con la
// tabla propia (qr-code-styling no trae el modo Kanji). qrcode-generator pasa el texto a bytes con una función global
// (`qrcode.stringToBytes`) que es la misma para crear-tarjeta y collage si se llega a ellas sin recargar la página: el modo
// Byte recibe los bytes UTF-8 ya hechos, uno por carácter, y la función de Shift_JIS se pone solo mientras se añade el texto.
import qrcode from "qrcode-generator";

import { QR_MODES, QrInputError, toSjisBytes, type QrMode } from "./qrdata";

export type QrCorrection = "L" | "M" | "Q" | "H";

/**
 * El texto en bytes UTF-8, uno por carácter. qrcode-generator y qr-code-styling guardan cada carácter del modo Byte como
 * un byte (Latin-1: «€» o «漢» se estropean); así llevan el UTF-8 y los lectores lo reconocen.
 */
export function utf8Binary(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let out = "";
  for (let i = 0; i < bytes.length; i += 0x2000) out += String.fromCharCode(...bytes.subarray(i, i + 0x2000));
  return out;
}

/** Versión 0 = la menor en la que cabe. Lanza QrInputError si no cabe. */
export function qrMatrix(payload: string, typeNumber: number, correction: QrCorrection, mode: QrMode) {
  const qr = qrcode(typeNumber as Parameters<typeof qrcode>[0], correction);
  const latin1 = qrcode.stringToBytes;
  if (mode === "kanji") qrcode.stringToBytes = toSjisBytes;
  try {
    qr.addData(mode === "byte" ? utf8Binary(payload) : payload, QR_MODES[mode]);
    qr.make();
  } catch {
    throw new QrInputError(typeNumber ? "version_too_small" : "too_long", { version: String(typeNumber), correction });
  } finally {
    qrcode.stringToBytes = latin1;
  }
  return qr;
}

export type QrMatrix = ReturnType<typeof qrMatrix>;
