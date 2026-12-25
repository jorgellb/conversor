// Manifiesto de la app instalable (8.3) por idioma (D-309): antes había uno solo que arrancaba en /es y mezclaba los
// accesos directos de los dos idiomas, y su único icono era el SVG, que iOS no usa ni Android puede recortar a su forma.
import type { MetadataRoute } from "next";

import type { Locale } from "../i18n/routing";
import { converterRoutes } from "./converter-route";
import { disabledByEnv } from "./flags";
import { nameOf, toolBySlugEs } from "./registry";
import { pagePath, SITE_NAME, toolPath } from "./site";

/** Accesos directos desde el icono instalado: el escáner (pensado para el móvil) y las dos más usadas. */
const SHORTCUTS = ["escaner-pdf", "unir-pdf", "comprimir-pdf"];

/** Dirección a la que el service worker recibe lo compartido (sw.js): la misma en los dos idiomas, nadie la ve. */
export const SHARE_ACTION = "compartir";

/** Tipos con los que la app instalada sale en «Compartir» (Android) y «Abrir con» (escritorio): los habituales de
 * convertir-archivo, no los 120 que reconoce (JSON, XML o TXT la pondrían en todas las listas). Cada uno, con el tipo
 * que lo convierte, para no ofrecerlo si su herramienta está apagada. */
const OPEN_WITH: { mime: string; kind: string; exts: string[] }[] = [
  { mime: "application/pdf", kind: "pdf", exts: [".pdf"] },
  { mime: "application/msword", kind: "doc", exts: [".doc"] },
  { mime: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", kind: "docx", exts: [".docx"] },
  { mime: "application/vnd.oasis.opendocument.text", kind: "odt", exts: [".odt"] },
  { mime: "application/rtf", kind: "rtf", exts: [".rtf"] },
  { mime: "application/vnd.ms-excel", kind: "xls", exts: [".xls"] },
  { mime: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", kind: "xlsx", exts: [".xlsx"] },
  { mime: "application/vnd.oasis.opendocument.spreadsheet", kind: "ods", exts: [".ods"] },
  { mime: "application/vnd.ms-powerpoint", kind: "ppt", exts: [".ppt"] },
  { mime: "application/vnd.openxmlformats-officedocument.presentationml.presentation", kind: "pptx", exts: [".pptx"] },
  { mime: "application/vnd.oasis.opendocument.presentation", kind: "odp", exts: [".odp"] },
  { mime: "application/epub+zip", kind: "epub", exts: [".epub"] },
  { mime: "image/jpeg", kind: "jpg", exts: [".jpg", ".jpeg"] },
  { mime: "image/png", kind: "png", exts: [".png"] },
  { mime: "image/webp", kind: "webp", exts: [".webp"] },
  { mime: "image/heic", kind: "heic", exts: [".heic", ".heif"] },
  { mime: "image/gif", kind: "gif", exts: [".gif"] },
  { mime: "image/tiff", kind: "tiff", exts: [".tif", ".tiff"] },
  { mime: "image/bmp", kind: "bmp", exts: [".bmp"] },
  { mime: "image/avif", kind: "avif", exts: [".avif"] },
  { mime: "image/svg+xml", kind: "svg", exts: [".svg"] },
  { mime: "audio/mpeg", kind: "mp3", exts: [".mp3"] },
  { mime: "audio/wav", kind: "wav", exts: [".wav"] },
  { mime: "audio/ogg", kind: "ogg", exts: [".ogg", ".oga"] },
  { mime: "audio/mp4", kind: "m4a", exts: [".m4a"] },
  { mime: "audio/flac", kind: "flac", exts: [".flac"] },
  { mime: "video/mp4", kind: "mp4", exts: [".mp4"] },
  { mime: "video/quicktime", kind: "mov", exts: [".mov"] },
  { mime: "video/webm", kind: "webm", exts: [".webm"] },
  { mime: "video/x-matroska", kind: "mkv", exts: [".mkv"] },
  { mime: "video/x-msvideo", kind: "avi", exts: [".avi"] },
  { mime: "model/stl", kind: "stl", exts: [".stl"] },
  { mime: "model/obj", kind: "obj", exts: [".obj"] },
  { mime: "model/3mf", kind: "3mf", exts: [".3mf"] },
];

/** Los tipos de OPEN_WITH que convertir-archivo puede convertir en este despliegue. */
export function openWithTypes(): Record<string, string[]> {
  const routes = converterRoutes();
  return Object.fromEntries(OPEN_WITH.filter((t) => routes[t.kind]?.length).map((t) => [t.mime, t.exts]));
}

export async function buildManifest(locale: Locale): Promise<MetadataRoute.Manifest> {
  // Los textos, leídos directamente: así no depende de la petición (lo usa también /manifest.webmanifest).
  const messages = (await import(`../../messages/${locale}.json`)).default as { meta: { homeDescription: string } };
  const shortcuts = SHORTCUTS.flatMap((slug) => {
    const tool = toolBySlugEs(slug);
    if (!tool || disabledByEnv(slug)) return [];
    return [
      {
        name: nameOf(tool, locale),
        url: toolPath(locale, tool),
        icons: [{ src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }],
      },
    ];
  });
  const types = openWithTypes();
  return {
    // El mismo `id` en los dos idiomas: instalarla desde /en o desde /es es la misma app.
    id: "/",
    name: SITE_NAME,
    short_name: SITE_NAME,
    description: messages.meta.homeDescription,
    lang: locale,
    dir: "ltr",
    start_url: `/${locale}`,
    scope: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: "#c9620a",
    icons: [
      { src: "/icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" },
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png", purpose: "any" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png", purpose: "any" },
      // A sangre y con el dibujo dentro de la zona segura: Android lo recorta en círculo, gota o cuadrado.
      { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
    shortcuts,
    // Compartir un archivo con la app (Android) o abrirlo con ella (Chromium de escritorio) lo lleva a convertir-archivo,
    // que mira qué es y ofrece sus conversiones (D-310). El service worker recibe lo compartido y lo guarda para la página.
    share_target: {
      action: `/${locale}/${SHARE_ACTION}`,
      method: "post",
      enctype: "multipart/form-data",
      params: { files: [{ name: "files", accept: [...Object.keys(types), ...Object.values(types).flat()] }] },
    },
    file_handlers: [{ action: pagePath(locale, "convertirArchivo"), accept: types }],
  };
}
