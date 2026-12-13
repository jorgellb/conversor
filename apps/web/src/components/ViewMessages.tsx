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

export type ViewNamespace = (typeof VIEW_NAMESPACES)[number];

type Messages = Record<string, unknown>;

/** Los mensajes sin los de las vistas ni los del servidor, más `extra`. */
export function pickMessages(all: Messages, extra: readonly string[] = []): Messages {
  const skip = new Set<string>([...VIEW_NAMESPACES.filter((ns) => !extra.includes(ns)), ...SERVER_ONLY_NAMESPACES]);
  return Object.fromEntries(Object.entries(all).filter(([key]) => !skip.has(key)));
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
