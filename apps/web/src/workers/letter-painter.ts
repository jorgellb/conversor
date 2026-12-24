/// <reference lib="webworker" />
// Pinta en un lienzo, con las letras del equipo, lo que las Noto de la web no tienen (D-412): emojis, símbolos, chino, árabe…
import { rightToLeft, type LetterFace, type LetterPainter } from "@conversor/client-tools";

const GENERIC = { sans: "sans-serif", serif: "serif", mono: "monospace" } as const;
const family = (face: LetterFace) => `"Conversor ${face.kind}", ${GENERIC[face.kind]}`;
const weight = (face: LetterFace) => (face.style.startsWith("bold") ? "700" : "400");
const slant = (face: LetterFace) => (face.style.endsWith("italic") ? "italic" : "normal");
const css = (face: LetterFace, px: number) => `${slant(face)} ${weight(face)} ${px}px ${family(face)}`;

/** Un tamaño grande, para que el redondeo de las medidas no cuente. */
const MEASURE_PX = 100;

/** `undefined` si este navegador no escribe en un lienzo dentro de un worker (Safari anterior a 16.4). */
export function letterPainter(): LetterPainter | undefined {
  if (typeof OffscreenCanvas === "undefined" || typeof FontFace === "undefined") return undefined;
  const ruler = new OffscreenCanvas(1, 1).getContext("2d");
  if (!ruler || typeof ruler.fillText !== "function") return undefined;
  const loaded = new Map<string, Promise<void>>();
  const widths = new Map<string, number>();
  return {
    load(face, bytes) {
      const key = `${face.kind}-${face.style}`;
      let done = loaded.get(key);
      if (!done) {
        const font = new FontFace(`Conversor ${face.kind}`, bytes.slice().buffer, {
          weight: weight(face),
          style: slant(face),
        });
        // Si no la admite, queda la genérica del equipo: solo cambia lo que va mezclado en una frase de derecha a izquierda.
        done = font.load().then(
          () => void self.fonts.add(font),
          () => undefined,
        );
        loaded.set(key, done);
      }
      return done;
    },
    measure(text, face) {
      const key = `${face.kind}-${face.style} ${text}`;
      let width = widths.get(key);
      if (width === undefined) {
        if (widths.size > 20_000) widths.clear();
        ruler.font = css(face, MEASURE_PX);
        width = ruler.measureText(text).width / MEASURE_PX;
        widths.set(key, width);
      }
      return width;
    },
    paint(text, face, px, color, outline) {
      ruler.font = css(face, px);
      const pad = Math.ceil(px * 0.5 + (outline?.width ?? 0) * px);
      const width = Math.ceil(ruler.measureText(text).width) + 2 * pad;
      const base = Math.ceil(px * 1.4) + pad;
      const height = base + Math.ceil(px * 0.8) + pad;
      const ctx = new OffscreenCanvas(width, height).getContext("2d", { willReadFrequently: true });
      if (!ctx) return null;
      ctx.font = css(face, px);
      ctx.textAlign = "left";
      ctx.direction = rightToLeft(text) ? "rtl" : "ltr";
      if (outline) {
        ctx.lineJoin = "round";
        ctx.strokeStyle = outline.color;
        ctx.lineWidth = outline.width * px;
        ctx.strokeText(text, pad, base);
      }
      ctx.fillStyle = color;
      ctx.fillText(text, pad, base);
      const { data } = ctx.getImageData(0, 0, width, height);
      let [top, bottom, left, right] = [height, -1, width, -1];
      for (let y = 0; y < height; y += 1)
        for (let x = 0; x < width; x += 1)
          if (data[(y * width + x) * 4 + 3]) {
            if (y < top) top = y;
            bottom = y;
            if (x < left) left = x;
            if (x > right) right = x;
          }
      if (bottom < 0) return null;
      const [w, h] = [right - left + 1, bottom - top + 1];
      const ink = new Uint8ClampedArray(w * h * 4);
      for (let y = 0; y < h; y += 1) {
        const from = ((top + y) * width + left) * 4;
        ink.set(data.subarray(from, from + w * 4), y * w * 4);
      }
      return { data: ink, width: w, height: h, left: left - pad, top: base - top };
    },
  };
}
