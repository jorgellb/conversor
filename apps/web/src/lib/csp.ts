// Política CSP por petición (12.4): nonce, WebAssembly y dominios de terceros solo en las páginas que los usan.
import registry from "@conversor/registry/registry.json";

import { CLOUD_CSP, cloudConfig } from "./cloud-config";

const TURNSTILE = "https://challenges.cloudflare.com";
// Botones de PayPal (D-273), solo en la página del pase: los dominios que pide la guía de CSP de PayPal.
const PAYPAL_SLUGS = new Set<string>(["pase", "pass"]);
const PAYPAL = {
  script: ["https://*.paypal.com", "https://*.paypalobjects.com"],
  connect: ["https://*.paypal.com", "https://*.paypalobjects.com"],
  frame: ["https://*.paypal.com"],
  img: ["https://*.paypal.com", "https://*.paypalobjects.com"],
};

// Páginas con Turnstile: herramientas que pueden subir archivos (servidor o híbridas), los dos conversores (pueden acabar
// en una herramienta de servidor), escaner-pdf (su OCR opcional al terminar sube el PDF a ocr-pdf) y la página del
// firmante de solicitar-firmas (el código de verificación lleva Turnstile, D-202).
const TURNSTILE_SLUGS = new Set<string>([
  "conversor-pdf",
  "pdf-converter",
  "convertir-archivo",
  "file-converter",
  "escaner-pdf",
  "pdf-scanner",
  "firmar-documento",
  "sign-document",
]);
// Páginas con la fila de orígenes del archivo (D-298): las de herramienta y los dos conversores.
const CONVERTER_SLUGS = ["conversor-pdf", "pdf-converter", "convertir-archivo", "file-converter"];
const TOOL_SLUGS = new Set<string>(CONVERTER_SLUGS);
for (const tool of (registry as { tools: { slug_es: string; slug_en: string; where: string }[] }).tools) {
  TOOL_SLUGS.add(tool.slug_es);
  TOOL_SLUGS.add(tool.slug_en);
  if (tool.where !== "client") {
    TURNSTILE_SLUGS.add(tool.slug_es);
    TURNSTILE_SLUGS.add(tool.slug_en);
  }
}

function origin(url: string | undefined): string {
  if (!url) return "";
  try {
    return new URL(url).origin;
  } catch {
    return "";
  }
}

export function buildCsp(nonce: string, pathname: string): string {
  const dev = process.env.NODE_ENV !== "production";
  const slug = pathname.split("/")[2] ?? "";
  const cloud = TOOL_SLUGS.has(slug) ? cloudConfig() : null;
  // Añadir un archivo desde un enlace pide sesión en la API también en las herramientas de navegador (D-298): Turnstile
  // se permite en todas las páginas de herramienta, y su script sigue cargándose solo al pedir esa sesión.
  const turnstile = TURNSTILE_SLUGS.has(slug) || Boolean(cloud?.importUrl);
  // blob: para leer resultados del navegador («Seguir con otra herramienta», vista previa del folleto).
  const connect = [
    "'self'",
    "blob:",
    origin(process.env.PUBLIC_API_URL),
    origin(process.env.PUBLIC_UPLOAD_URL),
    origin(process.env.PUBLIC_FILES_URL),
  ];
  if (turnstile) connect.push(TURNSTILE);
  if (dev) connect.push("ws:");
  const script = ["'self'", `'nonce-${nonce}'`, "'wasm-unsafe-eval'"];
  if (turnstile) script.push(TURNSTILE);
  // Google Drive, Dropbox y OneDrive solo en las páginas de herramientas y con su flag activo.
  const frame = turnstile ? [TURNSTILE, "blob:"] : ["blob:"];
  if (cloud) {
    for (const key of ["gdrive", "dropbox", "onedrive"] as const) {
      if (!cloud[key]) continue;
      script.push(...CLOUD_CSP[key].script);
      connect.push(...CLOUD_CSP[key].connect);
      frame.push(...CLOUD_CSP[key].frame);
    }
  }
  const img = ["'self'", "data:", "blob:"];
  // Vista previa del resultado (D-314): la imagen, el audio o el vídeo que ha salido, desde su descarga firmada.
  const media = ["'self'", "blob:"];
  const files = origin(process.env.PUBLIC_FILES_URL);
  if (TOOL_SLUGS.has(slug) && files) {
    img.push(files);
    media.push(files);
  }
  if (PAYPAL_SLUGS.has(slug)) {
    script.push(...PAYPAL.script);
    connect.push(...PAYPAL.connect);
    frame.push(...PAYPAL.frame);
    img.push(...PAYPAL.img);
  }
  if (dev) script.push("'unsafe-eval'");
  const directives = [
    "default-src 'self'",
    `script-src ${script.join(" ")}`,
    "style-src 'self' 'unsafe-inline'",
    `img-src ${img.join(" ")}`,
    `media-src ${media.join(" ")}`,
    "font-src 'self'",
    `connect-src ${connect.filter(Boolean).join(" ")}`,
    "worker-src 'self' blob:",
    // blob: para imprimir el PDF del lector con el visor del navegador (lector-pdf).
    `frame-src ${frame.join(" ")}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "manifest-src 'self'",
  ];
  if (!dev && (process.env.PUBLIC_WEB_URL ?? "").startsWith("https://")) directives.push("upgrade-insecure-requests");
  return directives.join("; ");
}
