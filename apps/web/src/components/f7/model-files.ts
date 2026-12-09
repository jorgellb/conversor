// Lo que los visores 3D necesitan antes de tener un modelo (D-257): qué archivos se abren, sus errores y cómo se
// escriben las medidas. Sin three.js: la página carga esto y three.js llega con `import()` al elegir un modelo.

export const MODEL_EXTS = ["stl", "obj", "3mf", "ply", "glb", "gltf", "amf"] as const;
export type ModelExt = (typeof MODEL_EXTS)[number];
export const MAX_MODEL_BYTES = 512 * 1024 * 1024;

export type ViewAngle = "isometrico" | "frontal" | "superior" | "lateral";

export class ModelError extends Error {
  constructor(
    readonly code: "UNSUPPORTED_FORMAT" | "CORRUPT_FILE" | "LIMIT_EXCEEDED" | "EMPTY" | "MISSING" | "KTX2" | "NO_WEBGL",
    detail = "",
  ) {
    super(detail || code);
  }
}

export function extOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot + 1).toLowerCase() : "";
}

export function isModel(name: string): boolean {
  return (MODEL_EXTS as readonly string[]).includes(extOf(name));
}

/** PNG del lienzo de un renderizador (con preserveDrawingBuffer o justo después de pintar). */
export function canvasPng(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("png"))), "image/png"),
  );
}

export function formatMm(value: number, locale: string): string {
  const digits = value >= 100 ? 1 : 2;
  return `${value.toLocaleString(locale, { maximumFractionDigits: digits })} mm`;
}
