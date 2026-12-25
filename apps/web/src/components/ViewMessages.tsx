// Mensajes de las vistas de una sola página (editores, collage, chat, administración…). El layout no los manda a todas
// las páginas: eran más de la mitad de los mensajes que viajaban en cada HTML (Lighthouse 1.3, D-197). Cada vista se
// envuelve con su propio proveedor, que sustituye al del layout, con los mensajes comunes más los suyos.
import { NextIntlClientProvider } from "next-intl";
import { getMessages } from "next-intl/server";
import type { ReactNode } from "react";

export const VIEW_NAMESPACES = [
  "collage",
  "editor",
  "formDesigner",
  "qr",
  "scanner",
  "copy",
  "signPdf",
  "viewer",
  "adminAi",
  "bookmarks",
  "chatPdf",
  "compare",
  "printjob",
  "admin",
  "account",
  "signRequest",
  "signerPage",
  "invoice",
  "mermaid",
  "tarjeta",
  "escribir",
  "zip",
  "visor3d",
  // Las páginas de categoría (D-271) los leen en el servidor y pasan al navegador solo las etiquetas del buscador.
  "categoryPage",
  // Pago del pase y ventas (D-273).
  "pass",
  "adminBilling",
  // Entrar y crear cuenta (D-276).
  "auth",
  // Ayuda y contacto (D-302) y páginas legales (D-304): se leen solo en el servidor.
  "help",
  "contact",
  "legalPage",
  // El buscador de la portada (ToolExplorer) y los dos conversores: la cabecera y las demás páginas los leen en el
  // servidor, y pasaban a todas las páginas (unos 5,7 KB).
  "home",
  "fileConverter",
  "converter",
  // montar-pdf y buscar-en-pdf (D-349): con sus textos de la contraseña y de por qué no se puede buscar, ya no cabían
  // en los comunes (test/mensajes-cliente.test.ts).
  "board",
  "search",
  // El recuadro de recortar-pdf y el de recortar-imagen (D-447), cada uno en su página.
  "crop",
  "cropImage",
  "zonesImage",
  "turnImage",
  "splitImage",
  "markImage",
] as const;

/**
 * Textos que solo lee el servidor (getTranslations): no hace falta mandarlos a ninguna página. Eran unos 6 KB de cada
 * HTML (precios, crear PDF, la ayuda de HEIC, las preguntas y límites de la herramienta, la 404, los metadatos y el pie).
 * test/mensajes-cliente.test.ts comprueba que ningún componente de cliente los usa.
 */
export const SERVER_ONLY_NAMESPACES = [
  "pricing",
  "createPdf",
  "heic",
  "faq",
  "limits",
  "notFound",
  "meta",
  "footer",
] as const;

/**
 * Textos de la plantilla de herramienta: ToolRunner, las vistas propias, de dónde se eligen los archivos, la contraseña,
 * los errores y lo que sale con el resultado (vista previa, enlace, correo, nube, pase, IA). Van solo con las páginas que
 * la pintan (las herramientas, los conversores y la página del firmante): la portada, los apartados, los precios, la
 * cuenta, la ayuda y las legales no los usan, y eran 18 KB (7 KB comprimidos) de cada HTML.
 */
export const TOOL_NAMESPACES = [
  "tool",
  "errors",
  "result",
  "password",
  "cloud",
  "ai",
  "passOffer",
  "linkShare",
  "mail",
  "metadata",
  "booklet",
] as const;

/** Lo que leen las fuentes de archivos (FileSources) de los dos conversores, que no pintan el resto de la plantilla. */
export const FILE_SOURCE_NAMESPACES = ["tool", "errors", "cloud"] as const;

/** De la plantilla, lo poco que se pinta fuera de ella: la estrella de favoritos de la portada y de los apartados. */
export const SHARED_TOOL_KEYS: Partial<Record<(typeof TOOL_NAMESPACES)[number], readonly string[]>> = {
  tool: ["favorite", "unfavorite"],
};

/**
 * Detalles de error (`errors.details`) que solo puede dar la herramienta de una vista: van con los textos de esa vista y no
 * a las demás páginas de herramienta (D-455).
 */
export const VIEW_DETAILS: Partial<Record<(typeof VIEW_NAMESPACES)[number], readonly string[]>> = {
  cropImage: ["crop_whole"],
  zonesImage: ["zones_none", "zones_format"],
  turnImage: ["turn_none"],
  splitImage: ["split_one", "split_many"],
  markImage: ["mark_text", "mark_logo"],
  visor3d: [
    "bgcode_crc",
    "bgcode_magic",
    "bgcode_metadata",
    "bgcode_thumbnails",
    "bgcode_truncated",
    "bgcode_version",
    "gcode_empty",
    "gcode_too_big",
  ],
};

const OFFICE_DETAILS = ["office_locked", "office_old", "office_big", "office_certificate", "office_cipher"];

/** Lo mismo para las herramientas que no tienen vista ni textos propios: van solo a la página de esa herramienta (D-464). */
export const TOOL_DETAILS: Readonly<Record<string, readonly string[]>> = {
  "crear-gif": ["gif_one"],
  "poster-en-varias-hojas": ["poster_room", "poster_sheets"],
  "comprimir-office": OFFICE_DETAILS,
  "desbloquear-office": OFFICE_DETAILS,
  "proteger-office": [...OFFICE_DETAILS, "protect_empty", "protect_twice"],
};

export type ViewNamespace = (typeof VIEW_NAMESPACES)[number] | (typeof TOOL_NAMESPACES)[number];

type Messages = Record<string, unknown>;

/**
 * Los mensajes sin los de las vistas, los de la plantilla (salvo `SHARED_TOOL_KEYS`) ni los del servidor, más `extra`.
 * Los de `extra` van enteros y con el mismo objeto que `all`: React no repite en la página lo que ya ha mandado. De los
 * errores se quitan los detalles de otras vistas (`VIEW_DETAILS`) y de otras herramientas (`TOOL_DETAILS`) que no sean `tool`.
 */
export function pickMessages(all: Messages, extra: readonly string[] = [], tool?: string): Messages {
  const skip = new Set<string>([
    ...VIEW_NAMESPACES.filter((ns) => !extra.includes(ns)),
    ...TOOL_NAMESPACES.filter((ns) => !extra.includes(ns)),
    ...SERVER_ONLY_NAMESPACES,
  ]);
  const picked = Object.fromEntries(Object.entries(all).filter(([key]) => !skip.has(key)));
  for (const [ns, keys] of Object.entries(SHARED_TOOL_KEYS)) {
    const source = all[ns] as Record<string, unknown> | undefined;
    if (!skip.has(ns) || !source || !keys) continue;
    picked[ns] = Object.fromEntries(keys.filter((k) => k in source).map((k) => [k, source[k]]));
  }
  const errors = picked.errors as { details?: Record<string, string> } | undefined;
  if (errors?.details) {
    const others = new Set([
      ...Object.entries(VIEW_DETAILS).flatMap(([ns, keys]) => (extra.includes(ns) ? [] : keys)),
      ...Object.entries(TOOL_DETAILS).flatMap(([slug, keys]) => (slug === tool ? [] : keys)),
    ]);
    for (const key of (tool && TOOL_DETAILS[tool]) || []) others.delete(key); // una familia comparte los suyos
    const details = Object.fromEntries(Object.entries(errors.details).filter(([key]) => !others.has(key)));
    picked.errors = { ...errors, details };
  }
  return picked;
}

export async function ViewMessages({
  namespaces,
  tool,
  children,
}: {
  namespaces: readonly ViewNamespace[];
  /** La herramienta de la página, para sus detalles de error propios. */
  tool?: string;
  children: ReactNode;
}) {
  if (!namespaces.length) return <>{children}</>;
  const messages = (await getMessages()) as Messages;
  return (
    <NextIntlClientProvider messages={pickMessages(messages, namespaces, tool)}>{children}</NextIntlClientProvider>
  );
}
