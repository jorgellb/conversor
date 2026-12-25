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

export type ViewNamespace = (typeof VIEW_NAMESPACES)[number] | (typeof TOOL_NAMESPACES)[number];

type Messages = Record<string, unknown>;

/**
 * Los mensajes sin los de las vistas, los de la plantilla (salvo `SHARED_TOOL_KEYS`) ni los del servidor, más `extra`.
 * Los de `extra` van enteros y con el mismo objeto que `all`: React no repite en la página lo que ya ha mandado.
 */
export function pickMessages(all: Messages, extra: readonly string[] = []): Messages {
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
  return picked;
}

export async function ViewMessages({
  namespaces,
  children,
}: {
  namespaces: readonly ViewNamespace[];
  children: ReactNode;
}) {
  if (!namespaces.length) return <>{children}</>;
  const messages = (await getMessages()) as Messages;
  return <NextIntlClientProvider messages={pickMessages(messages, namespaces)}>{children}</NextIntlClientProvider>;
}
