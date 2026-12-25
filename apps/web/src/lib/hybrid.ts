// Dónde se hace una herramienta híbrida (5.1, D-116, D-287): en el navegador siempre que se puede y en el servidor con
// archivos grandes, formatos que el navegador no decodifica, opciones que solo existen allí o, si el navegador empieza y
// no puede con el tamaño (memoria, píxeles), cuando el servidor sí puede.
import { toolErrorParts } from "./error-text";
import { extOf } from "./file-name";
import type { ClientSpec } from "./registry";

/** El de serie de `clientMaxMb` (runtime.ts), para cuando no se puede pedir la configuración. */
export const CLIENT_MAX_MB = 100;

const BROWSER_IMAGE = new Set(["jpg", "jpeg", "png", "webp", "gif", "bmp"]);

/** Las híbridas pasan al servidor con archivos grandes, formatos que el navegador no decodifica (5.1) u opciones que
 * solo existen allí (CMYK con perfil ICC, A.9). */
export function runsInBrowser(
  spec: Pick<ClientSpec, "where" | "inputs">,
  files: File[],
  clientMaxMb: number,
  values: Record<string, unknown> = {},
): boolean {
  if (spec.where === "client") return true;
  if (spec.where === "server") return false;
  if (values.color === "cmyk") return false;
  if (values.autoorientar === true) return false; // girar-pdf: Tesseract en el servidor (A.4, D-261)
  const total = files.reduce((n, f) => n + f.size, 0);
  if (total > clientMaxMb * 1024 * 1024) return false;
  if (spec.inputs.includes("tiff") || spec.inputs.includes("jpg"))
    return files.every((f) => BROWSER_IMAGE.has(extOf(f.name)) || extOf(f.name) === "pdf");
  return true;
}

/**
 * Píxeles que admite el servidor con su configuración de serie (`core/settings.py`, que la web no recibe): abrir una
 * imagen (`IMAGE_MAX_PIXELS`, imagenes-a-pdf) y «una sola imagen» de pdf-a-imagenes (el doble de `RENDER_MAX_PIXELS`,
 * `tools/pdf/pdf_a_imagenes.py`). En el navegador, la tira de páginas se queda en 50 MP.
 */
export const SERVER_PIXELS = { image_pixels: 100_000_000, stack_pixels: 100_000_000 } as const;

/** Lo que mide de alto como mucho «una sola imagen» en el servidor en JPG; el PNG llega a más y WEBP se queda en 16.383. */
const SERVER_SIDE = 65_500;

const PIXELS_RE = /^(image_pixels|stack_pixels):(\d+)>\d+$/;

/**
 * Si lo que el navegador no ha podido hacer en una híbrida lo puede hacer el servidor: sin memoria en el worker
 * (`browser_memory`, o el worker se ha caído), o más píxeles de los que admite la pestaña pero no más de los que admite el
 * servidor. Lo demás (un archivo dañado, una contraseña, un rango mal escrito) daría lo mismo allí.
 */
export function serverCanTake(spec: Pick<ClientSpec, "where">, code: string, detail = ""): boolean {
  if (spec.where !== "hybrid") return false;
  // El worker se ha caído: casi siempre es que se ha quedado sin memoria (sin red, el código ya es NETWORK).
  if (code === "INTERNAL") return detail === "worker";
  if (code !== "LIMIT_EXCEEDED") return false;
  if (detail === "browser_memory") return true;
  const side = /^stack_side:(\d+)>(\d+)$/.exec(detail);
  if (side) return Number(side[2]) > 16_383 && Number(side[1]) <= SERVER_SIDE;
  const m = PIXELS_RE.exec(detail);
  // Los megapíxeles vienen redondeados hacia arriba: 100 MP justos caben; 100,4 MP ya son «101» y no.
  return Boolean(m && Number(m[2]) * 1_000_000 <= SERVER_PIXELS[m[1] as keyof typeof SERVER_PIXELS]);
}

export type HybridRun<B, S> = { where: "browser"; result: B } | { where: "server"; result: S; retried: boolean };

/**
 * Ejecuta una herramienta donde toca. Si empieza en el navegador y este no puede con el tamaño, la repite en el servidor
 * (solo con conexión: `online` es tener la configuración). `server` es el camino de siempre: pide el pase antes de
 * subir nada si la herramienta lo necesita y el servidor aplica los límites del plan.
 */
export async function runHybrid<B, S>(opts: {
  spec: Pick<ClientSpec, "where">;
  inBrowser: boolean;
  online: boolean;
  browser: () => Promise<B>;
  server: () => Promise<S>;
}): Promise<HybridRun<B, S>> {
  if (!opts.inBrowser) return { where: "server", result: await opts.server(), retried: false };
  try {
    return { where: "browser", result: await opts.browser() };
  } catch (err) {
    const { code, detail } = toolErrorParts(err);
    if (!opts.online || !serverCanTake(opts.spec, code, detail)) throw err;
    return { where: "server", result: await opts.server(), retried: true };
  }
}
