"use client";

// Pintar un SVG con el propio navegador (D-411). Lo pide el worker, que no puede: `createImageBitmap` no admite SVG y un worker no
// tiene `<img>`. Como imagen, el SVG no ejecuta scripts ni descarga nada, y se ve igual que al abrirlo: con las letras del equipo.

export interface PaintJob {
  svg: string;
  width: number;
  height: number;
  background?: string;
}

const TIMEOUT_MS = 30_000;
const frame = () => new Promise((resolve) => setTimeout(resolve, 60));

function load(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const timer = setTimeout(() => reject(new Error("tarda demasiado")), TIMEOUT_MS);
    img.onload = () => {
      clearTimeout(timer);
      resolve(img);
    };
    img.onerror = () => {
      clearTimeout(timer);
      reject(new Error("no se puede abrir"));
    };
    img.src = src;
  });
}

/** El dibujo como mapa de bits, o `null` si este navegador no puede y tiene que hacerlo resvg. */
export async function paintSvg({ svg, width, height, background }: PaintJob): Promise<ImageBitmap | null> {
  // Con HTML dentro (`foreignObject`, como lo exporta draw.io), Chrome solo deja leer el lienzo si viene de un `data:`.
  const html = /<(?:[\w-]+:)?foreignObject\b/i.test(svg);
  const url = html
    ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
    : URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
  try {
    const img = await load(url);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    const draw = () => {
      ctx.clearRect(0, 0, width, height);
      if (background) {
        ctx.fillStyle = background;
        ctx.fillRect(0, 0, width, height);
      }
      ctx.drawImage(img, 0, 0, width, height);
    };
    // Un lienzo mayor de lo que admite el navegador se queda en blanco sin avisar: se comprueba en su última esquina.
    ctx.fillRect(width - 1, height - 1, 1, 1);
    if (ctx.getImageData(width - 1, height - 1, 1, 1).data[3] !== 255) return null;
    draw();
    if (/@font-face|<(?:[\w-]+:)?image\b/i.test(svg)) {
      // Safari da el dibujo por cargado antes que las letras y las fotos que lleva dentro: a la segunda ya están.
      await frame();
      draw();
    }
    ctx.getImageData(0, 0, 1, 1); // con HTML dentro, Safari no deja leer el lienzo
    return await createImageBitmap(canvas);
  } catch {
    return null;
  } finally {
    if (!html) URL.revokeObjectURL(url);
  }
}
