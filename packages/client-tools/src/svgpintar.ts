// Preparar un SVG para que lo pinte el navegador (D-411): en qué tamaño, y arreglado para que se pueda abrir como imagen
// suelta. Sin DOM: lo usa el worker; el dibujo lo hace la página (apps/web/src/lib/paint-svg.ts), que es la que tiene las letras
// de la persona. resvg, con las Noto, queda para cuando el navegador no puede.

/** Lo que puede ir antes del elemento raíz: declaración XML, comentarios y DOCTYPE (Illustrator le mete entidades). */
const PROLOG = /^\uFEFF?(?:\s+|<\?[\s\S]*?\?>|<!--[\s\S]*?-->|<!DOCTYPE(?:[^[>]*\[[\s\S]*?\]\s*|[^[>]*)>)*/i;
const ROOT = /^<((?:[\w.-]+:)?svg)(?=[\s/>])((?:[^>"']|"[^"]*"|'[^']*')*)>/i;

/** Los bytes como texto: UTF-8, UTF-16 con su marca o la codificación que declare el XML. */
export function svgText(bytes: Uint8Array): string {
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder("utf-16le").decode(bytes);
  if (bytes[0] === 0xfe && bytes[1] === 0xff) return new TextDecoder("utf-16be").decode(bytes);
  const head = String.fromCharCode(...bytes.subarray(0, 200));
  const label = /^(?:\xEF\xBB\xBF)?\s*<\?xml[^>]*\bencoding\s*=\s*["']([\w.:-]+)["']/i.exec(head)?.[1] ?? "utf-8";
  try {
    // Si la declaración se lee letra a letra, no es UTF-16 por mucho que lo diga.
    return new TextDecoder(/^utf-?16|^ucs/i.test(label) ? "utf-8" : label).decode(bytes);
  } catch {
    return new TextDecoder().decode(bytes);
  }
}

/** Si el texto es un SVG: su raíz, tras lo que pueda ir delante, es `<svg>`. */
export const isSvgText = (text: string) => ROOT.test(text.slice(PROLOG.exec(text)![0].length));

// Entidades de HTML que no existen en XML: con una sola, el navegador no abre el dibujo. Salen al copiar el SVG de una página.
const LATIN1 =
  "nbsp iexcl cent pound curren yen brvbar sect uml copy ordf laquo not shy reg macr deg plusmn sup2 sup3 acute micro para middot cedil sup1 ordm raquo frac14 frac12 frac34 iquest Agrave Aacute Acirc Atilde Auml Aring AElig Ccedil Egrave Eacute Ecirc Euml Igrave Iacute Icirc Iuml ETH Ntilde Ograve Oacute Ocirc Otilde Ouml times Oslash Ugrave Uacute Ucirc Uuml Yacute THORN szlig agrave aacute acirc atilde auml aring aelig ccedil egrave eacute ecirc euml igrave iacute icirc iuml eth ntilde ograve oacute ocirc otilde ouml divide oslash ugrave uacute ucirc uuml yacute thorn yuml";
const ENTITIES = new Map<string, number>([
  ...LATIN1.split(" ").map((name, i): [string, number] => [name, 160 + i]),
  ["ndash", 0x2013],
  ["mdash", 0x2014],
  ["lsquo", 0x2018],
  ["rsquo", 0x2019],
  ["ldquo", 0x201c],
  ["rdquo", 0x201d],
  ["bull", 0x2022],
  ["hellip", 0x2026],
  ["euro", 0x20ac],
  ["trade", 0x2122],
  ["larr", 0x2190],
  ["uarr", 0x2191],
  ["rarr", 0x2192],
  ["darr", 0x2193],
  ["minus", 0x2212],
  ["le", 0x2264],
  ["ge", 0x2265],
]);

/**
 * Arregla lo que impide abrir como imagen un SVG que dentro de una página sí se ve: entidades de HTML, «&» sueltos y prefijos sin
 * declarar (`xlink:`, `inkscape:`, `sketch:`…). Quita la declaración XML, que diría una codificación que ya no es.
 */
export function repairSvg(text: string): string {
  const declared = new Set(Array.from(text.matchAll(/<!ENTITY\s+([\w.:-]+)/g), (m) => m[1]));
  const parts = text
    .replace(/^\uFEFF?\s*<\?xml[\s\S]*?\?>\s*/i, "")
    .split(/(<!\[CDATA\[[\s\S]*?(?:\]\]>|$)|<!--[\s\S]*?(?:-->|$))/);
  const body = parts
    .map((part, i) =>
      i % 2
        ? part
        : part.replace(/&(#\d+;|#x[\da-f]+;|[A-Za-z][\w.:-]*;)?/gi, (all, entity?: string) => {
            if (!entity) return "&amp;";
            const name = entity.slice(0, -1);
            if (name[0] === "#" || /^(amp|lt|gt|quot|apos)$/.test(name) || declared.has(name)) return all;
            const code = ENTITIES.get(name);
            return code ? `&#${code};` : `&amp;${entity}`;
          }),
    )
    .join("");
  const prolog = PROLOG.exec(body)![0];
  const root = ROOT.exec(body.slice(prolog.length));
  if (!root) return body;
  const known = new Set(["xml", "xmlns", ...Array.from(body.matchAll(/\sxmlns:([\w.-]+)\s*=/g), (m) => m[1])]);
  const missing = new Set<string>();
  for (const tag of body.matchAll(/<\/?([A-Za-z_][\w.-]*)?(:?)((?:[^<>"']|"[^"]*"|'[^']*')*)>/g)) {
    if (tag[2] && tag[1] && !known.has(tag[1])) missing.add(tag[1]);
    for (const attr of tag[3].matchAll(/\s([A-Za-z_][\w.-]*):[\w.-]+\s*=\s*["']/g))
      if (!known.has(attr[1])) missing.add(attr[1]);
  }
  let extra = "";
  if (!root[1].includes(":") && !/\sxmlns\s*=/.test(root[2])) extra += ' xmlns="http://www.w3.org/2000/svg"';
  for (const prefix of missing)
    extra += ` xmlns:${prefix}="${prefix === "xlink" ? "http://www.w3.org/1999/xlink" : prefix === root[1].split(":")[0] ? "http://www.w3.org/2000/svg" : `urn:x-${prefix}`}"`;
  const at = prolog.length + 1 + root[1].length;
  return extra ? body.slice(0, at) + extra + body.slice(at) : body;
}

/**
 * Sin las imágenes que enlaza de internet o del disco de quien lo hizo: no se cargan nunca, y Chrome pinta en su lugar el icono
 * de imagen rota. Las que lleva dentro (`data:`) y las referencias a otra parte del dibujo se quedan.
 */
export function dropLinkedImages(text: string): string {
  return text.replace(/<(?:[\w.-]+:)?(?:image|feImage)(?=[\s/>])(?:[^>"']|"[^"]*"|'[^']*')*>/gi, (tag) =>
    tag.replace(/\s(?:[\w.-]+:)?href\s*=\s*(?:"(?!\s*(?:data:|#))[^"]*"|'(?!\s*(?:data:|#))[^']*')/gi, ""),
  );
}

const FINISHED = "*{animation-delay:-3600s!important;animation-iteration-count:1!important}";
const SMIL =
  /<((?:[\w.-]+:)?(?:animate(?:Transform|Motion|Color)?|set))(?=[\s/>])((?:[^>"']|"[^"]*"|'[^']*')*?)(\/>|>[\s\S]*?<\/\1\s*>)/gi;

/**
 * Una imagen no se mueve, y en el instante cero lo que entra con una animación aún no se ve (las tarjetas de estadísticas de GitHub
 * salían vacías). Se pinta como queda al acabar: con su último valor lo que se queda así, y sin animar lo que se repite o vuelve.
 */
export function finishAnimations(text: string): { svg: string; css: string } {
  const svg = text.replace(SMIL, (tag, name: string, attrs: string) => {
    const set = /set$/i.test(name) && attribute(attrs, "dur") === undefined;
    const stays = set || attribute(attrs, "fill") === "freeze";
    // Lo que espera a un clic o a pasar el ratón no ha ocurrido.
    const waits = /click|mouse|focus|key|indefinite/i.test(attribute(attrs, "begin") ?? "");
    if (!stays || waits || attribute(attrs, "repeatCount") === "indefinite") return "";
    // A un milisegundo del final: las que ya han acabado antes de empezar no cuentan (SMIL 3.0, primer intervalo).
    const timing = set ? 'begin="0s"' : 'begin="-999.999s" dur="1000s"';
    const rest = attrs.replace(/\s(?:begin|dur|end|min|max|repeatCount|repeatDur)\s*=\s*(?:"[^"]*"|'[^']*')/g, "");
    return `<${name} ${timing}${rest}${tag.slice(1 + name.length + attrs.length)}`;
  });
  return { svg, css: /animation|@keyframes/i.test(svg) ? FINISHED : "" };
}

const UNITS: Record<string, number> = {
  "": 1,
  px: 1,
  pt: 96 / 72,
  pc: 16,
  in: 96,
  cm: 96 / 2.54,
  mm: 96 / 25.4,
  q: 96 / 101.6,
  em: 16,
  rem: 16,
  ex: 8,
};

/** Una medida en píxeles; `null` si no la hay o es relativa a la página (`100%`, `auto`, `50vw`). */
function pixels(value: string | undefined): number | null {
  const m = /^\s*\+?(\d*\.?\d+(?:e[+-]?\d+)?)\s*([a-z%]*)\s*$/i.exec(value ?? "");
  const size = m && UNITS[m[2].toLowerCase()] ? Number(m[1]) * UNITS[m[2].toLowerCase()] : null;
  return size && Number.isFinite(size) ? size : null;
}

function attribute(attrs: string, name: string): string | undefined {
  const m = new RegExp(`(?:^|\\s)${name}\\s*=\\s*("([^"]*)"|'([^']*)')`).exec(attrs);
  return m ? (m[2] ?? m[3]) : undefined;
}

export interface SvgSize {
  width: number;
  height: number;
}

/** El tamaño que dice el propio dibujo (ancho y alto, o su `viewBox`), como lo entiende un navegador; `null` si no dice nada. */
export function svgSize(text: string): SvgSize | null {
  const attrs = ROOT.exec(text.slice(PROLOG.exec(text)![0].length))?.[2];
  if (attrs === undefined) return null;
  const style = attribute(attrs, "style") ?? "";
  const styled = (name: string) => new RegExp(`(?:^|;)\\s*${name}\\s*:\\s*([^;!]+)`, "i").exec(style)?.[1];
  const box = (attribute(attrs, "viewBox") ?? "")
    .trim()
    .split(/[\s,]+/)
    .map(Number);
  const view = box.length === 4 && box.every(Number.isFinite) && box[2] > 0 && box[3] > 0 ? box : null;
  const width = pixels(styled("width")) ?? pixels(attribute(attrs, "width"));
  const height = pixels(styled("height")) ?? pixels(attribute(attrs, "height"));
  if (width && height) return { width, height };
  if (!view) return null;
  if (width) return { width, height: (width * view[3]) / view[2] };
  if (height) return { width: (height * view[2]) / view[3], height };
  return { width: view[2], height: view[3] };
}

/**
 * El mismo dibujo con el tamaño en píxeles que se quiere puesto en la raíz: así cada navegador lo traza a esa resolución en vez de
 * ampliar una imagen ya hecha, y Firefox, que sin medidas no lo dibuja en un lienzo, también. `css` va dentro, en un `<style>`.
 */
export function sizedSvg(text: string, natural: SvgSize, width: number, height: number, css = ""): string {
  const start = PROLOG.exec(text)![0].length;
  const root = ROOT.exec(text.slice(start));
  if (!root) return text;
  const closed = /\/\s*$/.test(root[2]);
  let attrs = root[2].replace(/\/\s*$/, "").replace(/\s(?:width|height)\s*=\s*(?:"[^"]*"|'[^']*')/g, "");
  attrs = attrs.replace(/(\sstyle\s*=\s*)("[^"]*"|'[^']*')/, (_, key: string, value: string) => {
    const kept = value
      .slice(1, -1)
      .split(/;(?![^(]*\))/)
      .filter(
        (rule) => !/^\s*(?:(?:min-|max-)?(?:width|height)|position|margin[\w-]*|top|left|right|bottom)\s*:/i.test(rule),
      );
    return `${key}${value[0]}${kept.join(";")}${value[0]}`;
  });
  if (attribute(attrs, "viewBox") === undefined) attrs += ` viewBox="0 0 ${natural.width} ${natural.height}"`;
  const style = css ? `<${root[1].replace(/svg$/i, "style")}>${css}</${root[1].replace(/svg$/i, "style")}>` : "";
  const open = `<${root[1]}${attrs} width="${width}" height="${height}"${closed && !style ? "/" : ""}>${style}`;
  return text.slice(0, start) + open + (closed && style ? `</${root[1]}>` : "") + text.slice(start + root[0].length);
}
