// Girar y voltear (girar-imagen, D-453). Aparte, sin importar nada: la página lo enseña con las mismas cuentas.
export type Flip = "no" | "horizontal" | "vertical";

/** Primero se gira, en grados y en el sentido de las agujas del reloj; después se voltea. */
export interface Turn {
  giro: 0 | 90 | 180 | 270;
  voltear: Flip;
}

const right = (n: number) => (((n % 360) + 360) % 360) as Turn["giro"];

/** Girar un cuarto más lo que ya se ve: volteada, el giro de dentro va al revés. */
export const rotated = (t: Turn, by: 90 | -90): Turn => ({
  ...t,
  giro: right(t.giro + (t.voltear === "no" ? by : -by)),
});

/** Voltear lo que ya se ve. Dos veces igual no hace nada, y una de cada es media vuelta. */
export function flipped(t: Turn, how: "horizontal" | "vertical"): Turn {
  if (t.voltear === "no") return { ...t, voltear: how };
  return { giro: t.voltear === how ? t.giro : right(t.giro + 180), voltear: "no" };
}

/** Si no cambia nada. Media vuelta y volteada de las dos formas no se puede escribir, así que basta con mirar los dos valores. */
export const isStill = (t: Turn) => t.giro === 0 && t.voltear === "no";

export const turnedSize = (image: { width: number; height: number }, t: Turn) =>
  t.giro % 180 ? { width: image.height, height: image.width } : { width: image.width, height: image.height };

/** Matriz del lienzo (a, b, c, d, e, f) para dibujar la imagen ya girada. Son enteros: ningún píxel se mezcla con otro. */
export function turnMatrix(
  image: { width: number; height: number },
  t: Turn,
): [number, number, number, number, number, number] {
  const { width: w, height: h } = image;
  const turn = {
    0: [1, 0, 0, 1, 0, 0],
    90: [0, 1, -1, 0, h, 0],
    180: [-1, 0, 0, -1, w, h],
    270: [0, -1, 1, 0, 0, w],
  }[t.giro];
  const [a, b, c, d, e, f] = turn;
  const size = turnedSize(image, t);
  if (t.voltear === "horizontal") return [-a, b, -c, d, size.width - e, f];
  if (t.voltear === "vertical") return [a, -b, c, -d, e, size.height - f];
  return [a, b, c, d, e, f];
}

/** Los mismos píxeles, girados. */
export function turnPixels(pixels: Uint32Array, image: { width: number; height: number }, t: Turn): Uint32Array {
  const [a, b, c, d, e, f] = turnMatrix(image, t);
  const { width } = turnedSize(image, t);
  const out = new Uint32Array(pixels.length);
  // El centro del píxel (x, y) es (x + ½, y + ½): con enteros, media unidad se va con los signos.
  const ox = e + (a + c - 1) / 2;
  const oy = f + (b + d - 1) / 2;
  for (let y = 0, i = 0; y < image.height; y += 1)
    for (let x = 0; x < image.width; x += 1, i += 1) out[(b * x + d * y + oy) * width + a * x + c * y + ox] = pixels[i];
  return out;
}
