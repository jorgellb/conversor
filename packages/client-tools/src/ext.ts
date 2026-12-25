// Extensiones de archivo y sus alias (los mismos que EXT_ALIASES de core/filetype.py; tests/test_filetype_cases.py lo
// comprueba). Aparte de filetype.ts, que detecta el tipo por bytes: la plantilla de herramienta solo necesita esto, y
// con filetype.ts cargaba en todas las herramientas la detección entera (unos 15 KB sin comprimir) antes de hidratar.

export const EXT_ALIASES: Record<string, string> = {
  jpeg: "jpg",
  tif: "tiff",
  heif: "heic",
  hif: "heic",
  htm: "html",
  mht: "mhtml",
  markdown: "md",
  oga: "ogg",
  aif: "aiff",
  ssa: "ass",
  yml: "yaml",
  tgz: "gz",
  tbz2: "bz2",
  tbz: "bz2",
  txz: "xz",
  vcard: "vcf",
  ical: "ics",
  ifb: "ics",
  dio: "drawio",
  latex: "tex",
  midi: "mid",
  kar: "mid",
  rmi: "mid",
  mermaid: "mmd",
  gco: "gcode",
  g: "gcode",
};

export function normalizeExt(ext: string): string {
  const e = ext.toLowerCase().replace(/^\./, "");
  return EXT_ALIASES[e] ?? e;
}

/**
 * Las extensiones que valen para una lista de formatos: cada una con sus alias (para «ass», también «ssa»). Es lo que
 * debe ir en el `accept` del selector de archivos; antes los .ssa, .yml o .htm ni se podían elegir.
 */
export function withAliases(exts: readonly string[]): string[] {
  const wanted = new Set(exts);
  return [...exts, ...Object.keys(EXT_ALIASES).filter((alias) => wanted.has(EXT_ALIASES[alias]) && !wanted.has(alias))];
}

export function extOfName(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? normalizeExt(name.slice(dot + 1)) : "";
}
