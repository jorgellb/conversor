// Nombre, extensión y tamaño de un archivo tal como se enseñan en la página (ToolRunner y la lista de archivos, D-316).
import { normalizeExt, withAliases } from "@conversor/client-tools/filetype";

/** El nombre sin la extensión (con ella si no tiene, o si es todo extensión, como «.htaccess»). */
export function stemOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(0, dot) : name;
}

/**
 * El nombre partido para recortarlo por el medio: lo que se puede recortar y el final que siempre se ve (los últimos
 * caracteres del nombre y la extensión). Recortado por el final, «informe-parte1.pdf» e «informe-parte2.pdf» quedaban
 * iguales («informe-par….pdf») en la lista de resultados de dividir-pdf en el móvil.
 */
export function nameParts(name: string, tail = 8): [string, string] {
  const stem = stemOf(name);
  const ext = name.slice(stem.length);
  const chars = Array.from(stem);
  if (chars.length <= tail * 2) return [stem, ext];
  return [chars.slice(0, -tail).join(""), chars.slice(-tail).join("") + ext];
}

/**
 * La extensión con los mismos alias que el servidor (core/filetype.py): «.ssa» es «ass», «.yml» es «yaml», «.htm» es
 * «html»… Antes solo se traducían jpeg y tif, y un .ssa se rechazaba en ass-a-srt aunque el servidor lo admite.
 */
export function extOf(name: string): string {
  return normalizeExt(name.split(".").pop() ?? "");
}

/** El `accept` del selector de archivos para unos formatos, con sus alias (si no, el .ssa ni se podía elegir). */
export function acceptOf(inputs: readonly string[]): string {
  return withAliases(inputs)
    .map((e) => `.${e}`)
    .join(",");
}

export function formatSize(bytes: number, locale: string): string {
  const units = ["B", "KB", "MB", "GB"];
  let v = bytes;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v.toLocaleString(locale, { maximumFractionDigits: i ? 1 : 0 })} ${units[i]}`;
}
