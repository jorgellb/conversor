// Lo que busca el buscador de la cabecera (D-312): las herramientas encendidas de un idioma, con las palabras que no
// están en el nombre (formatos que admite y da, y los nombres de sus alias: «PUB a PDF» lleva a publisher-a-pdf).
import type { Locale } from "@/i18n/routing";

import { disabledByEnv } from "./flags";
import { nameOf, slugOf, summaryOf, TOOLS } from "./registry";
import type { Searchable } from "./search";
import { saidOf } from "./search-words";
import { toolPath } from "./site";

export type SearchTool = Searchable & { id: string; href: string; client: boolean };

/** Las más usadas: la portada las enseña y el buscador las propone antes de escribir. */
export const POPULAR = [
  "comprimir-pdf",
  "unir-pdf",
  "word-a-pdf",
  "pdf-a-word",
  "jpg-a-pdf",
  "pdf-a-jpg",
  "ocr-pdf",
  "dividir-pdf",
];

export function searchIndex(locale: Locale): { tools: SearchTool[]; popular: string[] } {
  const active = TOOLS.filter((tool) => !disabledByEnv(tool.slug_es));
  const aliases = new Map<string, string[]>();
  for (const alias of active.filter((t) => t.canonical_of))
    aliases.set(alias.canonical_of!, [...(aliases.get(alias.canonical_of!) ?? []), nameOf(alias, locale)]);
  const tools = active
    .filter((tool) => !tool.canonical_of)
    .map((tool) => ({
      id: tool.slug_es,
      slug: slugOf(tool, locale),
      href: toolPath(locale, tool),
      name: nameOf(tool, locale),
      summary: summaryOf(tool, locale),
      extra:
        [...new Set([...tool.inputs, ...tool.outputs])].join(" ") +
        (aliases.has(tool.slug_es) ? ` ${aliases.get(tool.slug_es)!.join(" ")}` : "") +
        // Su nombre de antes, para quien lo busca por él (y según lo escribe).
        (tool.path_es ? ` ${tool.slug_es}` : ""),
      said: saidOf(tool.slug_es, locale),
      client: tool.where === "client",
    }));
  const ids = new Set(tools.map((t) => t.id));
  return { tools, popular: POPULAR.filter((id) => ids.has(id)) };
}
