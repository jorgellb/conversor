// A qué tamaño se ve cada imagen dentro de un documento de Office o de LibreOffice (comprimir-office, D-464): con eso se sabe
// cuántos píxeles le sobran. En los Web Workers no hay DOMParser: se recorren las etiquetas, que es lo único que hace falta.

/** Una vez que se usa la imagen: lo que mide entera, en pulgadas; a página completa, si no se sabe; o en mosaico, que depende de sus píxeles. */
export type Use = { width: number; height: number } | "page" | "tile";
export type Uses = Map<string, Use[]>;

const EMU = 914_400;
const TAG = /<(\/?)([^\s<>/!?]+)((?:[^<>"']|"[^"]*"|'[^']*')*?)(\/?)>/g;

const plain = (s: string) =>
  s
    .replace(/&(?:quot|#34);/g, '"')
    .replace(/&(?:apos|#39);/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&");

/** Un atributo por su nombre local (con o sin prefijo). */
export function attribute(attrs: string, name: string): string | undefined {
  const m = new RegExp(`(?:^|\\s)(?:[\\w.-]+:)?${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`).exec(attrs);
  return m ? plain(m[1] ?? m[2]) : undefined;
}

/** Recorre las etiquetas con su nombre local. */
export function eachTag(
  xml: string,
  open: (name: string, attrs: string) => void,
  close?: (name: string) => void,
): void {
  for (const [, end, full, attrs, self] of xml.matchAll(TAG)) {
    const name = full.slice(full.indexOf(":") + 1);
    if (end) close?.(name);
    else {
      open(name, attrs);
      if (self) close?.(name);
    }
  }
}

const add = (uses: Uses, key: string, use: Use) => {
  const list = uses.get(key);
  if (list) list.push(use);
  else uses.set(key, [use]);
};

interface Frame {
  kind: "shape" | "group" | "other";
  size?: [number, number];
  inner?: [number, number];
  fills: Fill[];
}
interface Fill {
  id: string;
  /** Qué parte de la imagen se ve, de 0 a 1: el resto está recortado, pero sigue dentro. */
  seen: [number, number];
  tile: boolean;
}

const FRAMES: Record<string, Frame["kind"]> = {
  pic: "shape",
  sp: "shape",
  wsp: "shape",
  cxnSp: "shape",
  grpSp: "group",
  wgp: "group",
  graphicFrame: "other",
};

/** «10000» (milésimas de punto porcentual) o «10%» en el formato estricto. */
const share = (value: string | undefined) =>
  value === undefined ? 0 : value.endsWith("%") ? Number.parseFloat(value) / 100 : Number(value) / 100_000;

/** Word, PowerPoint y Excel: las imágenes de una parte (diapositiva, documento, dibujo) por su identificador de relación. */
export function drawingUses(xml: string): Uses {
  const uses: Uses = new Map();
  const frames: Frame[] = [];
  let fill: Fill | null = null;
  /** En Word, lo que ocupa en el renglón; manda sobre la medida del dibujo. */
  let extent: [number, number] | null = null;
  const pair = (attrs: string): [number, number] => [
    Number(attribute(attrs, "cx") ?? 0),
    Number(attribute(attrs, "cy") ?? 0),
  ];
  eachTag(
    xml,
    (name, attrs) => {
      if (Object.hasOwn(FRAMES, name)) frames.push({ kind: FRAMES[name], fills: [] });
      else if (name === "blipFill") fill = { id: "", seen: [1, 1], tile: false };
      else if (name === "blip") {
        const id = attribute(attrs, "embed");
        if (id && fill) fill.id = id;
        else if (id) add(uses, id, "page");
      } else if (name === "srcRect" && fill) {
        const cut = (a: string, b: string) =>
          Math.max(0.01, 1 - share(attribute(attrs, a)) - share(attribute(attrs, b)));
        fill.seen = [cut("l", "r"), cut("t", "b")];
      } else if (name === "tile" && fill) fill.tile = true;
      else if (name === "picture" || (name === "fill" && /\btype\s*=\s*["'](?:tile|pattern)/.test(attrs))) {
        // El fondo de una hoja de Excel y el de una página de Word se repiten a su tamaño: encogerlos cambiaría el dibujo.
        const id = attribute(attrs, "id") ?? attribute(attrs, "relid");
        if (id) add(uses, id, "tile");
      } else if (name === "extent") extent = pair(attrs);
      else if (name === "ext" && frames.length && /\bcx\s*=/.test(attrs)) frames.at(-1)!.size ??= pair(attrs);
      else if (name === "chExt" && frames.length) frames.at(-1)!.inner ??= pair(attrs);
    },
    (name) => {
      if (name === "inline" || name === "anchor") extent = null;
      else if (name === "blipFill" && fill) {
        const at = frames.at(-1);
        if (!fill.id) fill = null;
        else if (at?.kind === "shape") at.fills.push(fill);
        else add(uses, fill.id, fill.tile ? "tile" : "page");
        fill = null;
      } else if (Object.hasOwn(FRAMES, name)) {
        const done = frames.pop();
        if (!done) return;
        // Dentro de un grupo, las medidas son las del grupo por dentro: se pasan a las de fuera, uno a uno.
        let [kx, ky] = [1, 1];
        for (const g of frames)
          if (g.kind === "group" && g.size && g.inner?.[0] && g.inner[1]) {
            kx *= g.size[0] / g.inner[0];
            ky *= g.size[1] / g.inner[1];
          }
        let [w, h] = done.size ?? [0, 0];
        if (extent && !frames.length) [w, h] = [Math.max(w, extent[0]), Math.max(h, extent[1])];
        for (const { id, seen, tile } of done.fills)
          add(
            uses,
            id,
            tile
              ? "tile"
              : w > 0 && h > 0
                ? { width: (w * kx) / EMU / seen[0], height: (h * ky) / EMU / seen[1] }
                : "page",
          );
      }
    },
  );
  return uses;
}

const UNITS: Record<string, number> = { in: 1, cm: 1 / 2.54, mm: 1 / 25.4, pt: 1 / 72, pc: 1 / 6, px: 1 / 96 };
const inches = (length: string | undefined) => {
  const m = /^(-?[\d.]+)(in|cm|mm|pt|pc|px)$/.exec(length ?? "");
  return m ? Number(m[1]) * UNITS[m[2]] : 0;
};

/** LibreOffice: las imágenes de `content.xml` o `styles.xml`, por su ruta dentro del archivo. */
export function odfUses(xml: string): Uses {
  const uses: Uses = new Map();
  // Con un recorte («fo:clip»), el marco enseña solo una parte: no se sabe cuánto mide entera.
  const clipped = new Set<string>();
  let style = "";
  eachTag(xml, (name, attrs) => {
    if (name === "style") style = attribute(attrs, "name") ?? "";
    else if (name === "graphic-properties" && /\brect\([^)]*[1-9]/.test(attribute(attrs, "clip") ?? ""))
      clipped.add(style);
  });
  const frames: (Use | null)[] = [];
  eachTag(
    xml,
    (name, attrs) => {
      if (name === "frame") {
        const [width, height] = [inches(attribute(attrs, "width")), inches(attribute(attrs, "height"))];
        const known = width > 0 && height > 0 && !clipped.has(attribute(attrs, "style-name") ?? "");
        frames.push(known ? { width, height } : "page");
        return;
      }
      if (name !== "image" && name !== "fill-image" && name !== "background-image") return;
      const path = attribute(attrs, "href")?.replace(/^\.\//, "");
      if (path) add(uses, path, name === "image" ? (frames.at(-1) ?? "page") : "tile");
    },
    (name) => {
      if (name === "frame") frames.pop();
    },
  );
  return uses;
}

/** Tamaño de la página o de la diapositiva, en pulgadas, para las imágenes de las que no se sabe cuánto ocupan. */
export function pageInches(xml: string): { width: number; height: number } {
  let [width, height] = [0, 0];
  const grow = (w: number, h: number) => {
    width = Math.max(width, w);
    height = Math.max(height, h);
  };
  eachTag(xml, (name, attrs) => {
    if (name === "sldSz") grow(Number(attribute(attrs, "cx")) / EMU, Number(attribute(attrs, "cy")) / EMU);
    else if (name === "pgSz") grow(Number(attribute(attrs, "w")) / 1440, Number(attribute(attrs, "h")) / 1440);
    else if (name === "page-layout-properties")
      grow(inches(attribute(attrs, "page-width")), inches(attribute(attrs, "page-height")));
  });
  // Las hojas de cálculo no lo dicen: un A4 tumbado.
  return width > 0 && height > 0 ? { width, height } : { width: 11.7, height: 8.3 };
}

/** Por cuánto se puede encoger la imagen sin que se note a esos puntos por pulgada; 1, si no le sobra casi nada. */
export function neededScale(
  size: { width: number; height: number },
  uses: Use[],
  page: { width: number; height: number },
  dpi: number,
): number {
  if (!uses.length || uses.includes("tile")) return 1;
  let scale = 0;
  for (const use of uses) {
    const { width, height } = use === "page" ? page : (use as { width: number; height: number });
    scale = Math.max(scale, (width * dpi) / size.width, (height * dpi) / size.height);
  }
  return scale > 0.85 ? 1 : scale;
}
