// Lo que es del documento y no de una página: capas, marcadores, destinos con nombre, numeración, título, idioma y adjuntos
// (D-377). Al copiar páginas a un PDF nuevo no viaja nada de eso si no se copia aparte: los marcadores y la numeración se
// perdían, los enlaces por nombre (LaTeX y muchos de Word) no llevaban a ningún sitio y las capas ocultas salían a la vista.
import {
  PDFArray,
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFName,
  PDFNull,
  PDFNumber,
  PDFRef,
  PDFString,
  type PDFObject,
  type PDFObjectCopier,
  type PDFPage,
} from "@cantoo/pdf-lib";

const name = (n: string) => PDFName.of(n);
/** Niveles de marcadores que se siguen: un archivo dañado puede encadenarlos sin fin. */
const MAX_DEPTH = 64;

/** Copia de páginas de un documento a otro: qué página del original es cuál en el nuevo. */
export interface PageCopy {
  src: PDFDocument;
  out: PDFDocument;
  copier: PDFObjectCopier;
  /** Página de cada índice de `indices`, en el mismo orden. */
  pages: PDFPage[];
  indices: number[];
  /** Referencia en el documento nuevo de un objeto del original, si se ha copiado. */
  target: (ref: PDFRef) => PDFRef | undefined;
  /** El contenido ha cambiado de sitio en la hoja: los destinos llevan a la página, no a un punto de ella. */
  moved?: boolean;
}

/** Un documento rehecho página por página, cada una en una hoja nueva (al cambiar el tamaño). */
export function pageForPage(src: PDFDocument, out: PDFDocument, copier: PDFObjectCopier): PageCopy {
  const pages = out.getPages();
  const to = new Map(src.getPages().map((page, i) => [page.ref, pages[i].ref]));
  return { src, out, copier, pages, indices: pages.map((_, i) => i), target: (ref) => to.get(ref), moved: true };
}

// `lookupMaybe` de pdf-lib lanza un error si el tipo no es el esperado; aquí lo que está mal escrito se trata como ausente.
export function dictAt(dict: PDFDict | undefined, key: string): PDFDict | undefined {
  const value = dict?.lookup(name(key));
  return value instanceof PDFDict ? value : undefined;
}

export function arrayAt(dict: PDFDict | undefined, key: string): PDFArray | undefined {
  const value = dict?.lookup(name(key));
  return value instanceof PDFArray ? value : undefined;
}

const isText = (value: unknown): value is PDFString | PDFHexString =>
  value instanceof PDFString || value instanceof PDFHexString;

export const textOf = (value: unknown): string => (isText(value) ? value.decodeText() : "");

const refsOf = (array: PDFArray | undefined): PDFRef[] =>
  array ? array.asArray().filter((item): item is PDFRef => item instanceof PDFRef) : [];

/** Hojas de un árbol de nombres o de números: pares clave y valor, en orden. */
function treeLeaves(root: PDFDict | undefined, key: "Names" | "Nums"): [PDFObject, PDFObject][] {
  const leaves: [PDFObject, PDFObject][] = [];
  const seen = new Set<PDFDict>();
  const pending = root ? [root] : [];
  while (pending.length) {
    const node = pending.pop()!;
    if (seen.has(node)) continue;
    seen.add(node);
    const pairs = arrayAt(node, key);
    for (let i = 0; pairs && i + 1 < pairs.size(); i += 2) {
      const at = pairs.lookup(i);
      if (at) leaves.push([at, pairs.get(i + 1)]);
    }
    const kids = arrayAt(node, "Kids");
    for (let i = (kids?.size() ?? 0) - 1; i >= 0; i -= 1) {
      const kid = kids!.lookup(i);
      if (kid instanceof PDFDict) pending.push(kid);
    }
  }
  return leaves;
}

/**
 * Lo que se lee de un documento de origen, una sola vez: al sacar cada página a su PDF se copia miles de veces del mismo. Vale
 * porque el origen no se cambia mientras se copia de él.
 */
function once<T>(read: (doc: PDFDocument) => T): (doc: PDFDocument) => T {
  const known = new WeakMap<PDFDocument, { value: T }>();
  return (doc) => {
    let entry = known.get(doc);
    if (!entry) known.set(doc, (entry = { value: read(doc) }));
    return entry.value;
  };
}

// ---------------------------------------------------------------- destinos

/** Busca el destino de un enlace o de un marcador: escrito tal cual o por su nombre, en los dos sitios donde se guardan. */
export const destinations = once((doc): ((value: unknown) => PDFArray | undefined) => {
  let named: Map<string, PDFArray> | undefined;
  const add = (map: Map<string, PDFArray>, key: string, raw: PDFObject | undefined) => {
    const value = raw instanceof PDFRef ? doc.context.lookup(raw) : raw;
    const dest = value instanceof PDFDict ? arrayAt(value, "D") : value;
    if (dest instanceof PDFArray && !map.has(key)) map.set(key, dest);
  };
  return (raw) => {
    const value = raw instanceof PDFRef ? doc.context.lookup(raw) : raw;
    if (value instanceof PDFArray) return value;
    if (!isText(value) && !(value instanceof PDFName)) return undefined;
    if (!named) {
      named = new Map();
      for (const [key, dest] of treeLeaves(dictAt(dictAt(doc.catalog, "Names"), "Dests"), "Names"))
        add(named, textOf(key), dest);
      for (const [key, dest] of dictAt(doc.catalog, "Dests")?.entries() ?? []) add(named, key.decodeText(), dest);
    }
    return named.get(value.decodeText());
  };
});

/** Dónde lleva un enlace o un marcador: el diccionario y la clave que lo dicen, si va dentro del documento. */
function destHolder(node: PDFDict): [PDFDict, string] | undefined {
  if (node.has(name("Dest"))) return [node, "Dest"];
  const action = dictAt(node, "A");
  const kind = action?.lookup(name("S"));
  return action?.has(name("D")) && (!kind || kind === name("GoTo")) ? [action, "D"] : undefined;
}

export function destOf(node: PDFDict, resolve: (value: unknown) => PDFArray | undefined): PDFArray | undefined {
  const holder = destHolder(node);
  return holder && resolve(holder[0].get(name(holder[1])));
}

/** Página del original a la que lleva: por su referencia o, en archivos que no siguen la norma, por su posición. */
function destPage(doc: PDFDocument, dest: PDFArray): PDFRef | undefined {
  const first = dest.size() ? dest.get(0) : undefined;
  if (first instanceof PDFRef) return first;
  return first instanceof PDFNumber ? doc.getPages()[first.asNumber()]?.ref : undefined;
}

/** El destino en el documento nuevo; sin página, no lleva a ningún sitio, pero el enlace no se cae. */
function movedDest(copy: PageCopy, dest: PDFArray, page: PDFRef | undefined): PDFArray {
  const moved = PDFArray.withContext(copy.out.context);
  moved.push(page ?? PDFNull);
  if (copy.moved) [name("XYZ"), PDFNull, PDFNull, PDFNull].forEach((part) => moved.push(part));
  else for (let i = 1; i < dest.size(); i += 1) moved.push(copy.copier.copy(dest.get(i)));
  return moved;
}

/** Los enlaces por nombre pasan a llevar escrita su página: la lista de nombres del original no se copia. */
export function directLinks(copy: PageCopy): void {
  const resolve = destinations(copy.src);
  for (const page of copy.pages) {
    const annots = arrayAt(page.node, "Annots");
    for (let i = 0; annots && i < annots.size(); i += 1) {
      const annot = annots.lookup(i);
      const holder = annot instanceof PDFDict ? destHolder(annot) : undefined;
      if (!holder) continue;
      const value = holder[0].lookup(name(holder[1]));
      if (value instanceof PDFArray) continue;
      const dest = resolve(value);
      const from = dest && destPage(copy.src, dest);
      if (dest) holder[0].set(name(holder[1]), movedDest(copy, dest, from && copy.target(from)));
    }
  }
}

// ---------------------------------------------------------------- marcadores

export interface OutlineNode {
  title: PDFObject;
  dest?: PDFArray;
  /** Acción que no es ir a una página (abrir una web). */
  action?: PDFObject;
  children: OutlineNode[];
  open: boolean;
  /** Color y estilo (negrita, cursiva). */
  look: [PDFName, PDFObject][];
}

/** Un marcador del original, con lo que hace falta para copiarlo. */
interface SourceItem {
  item: PDFDict;
  dest?: PDFArray;
  page?: PDFRef;
  children: SourceItem[];
}

const sourceOutline = once((doc): SourceItem[] => {
  const resolve = destinations(doc);
  const seen = new Set<PDFDict>();
  const walk = (parent: PDFDict | undefined, depth: number): SourceItem[] => {
    const items: SourceItem[] = [];
    let item = dictAt(parent, "First");
    while (item && !seen.has(item) && depth < MAX_DEPTH) {
      seen.add(item);
      const dest = destOf(item, resolve);
      items.push({ item, dest, page: dest && destPage(doc, dest), children: walk(item, depth + 1) });
      item = dictAt(item, "Next");
    }
    return items;
  };
  return walk(dictAt(doc.catalog, "Outlines"), 0);
});

/**
 * Marcadores del original cuyas páginas están en la copia. Un capítulo cuya página se ha quitado se queda si le quedan
 * apartados, y lleva al primero de ellos.
 */
export function copyOutline(copy: PageCopy): OutlineNode[] {
  const complete = new Set(copy.indices).size === copy.src.getPageCount();
  const walk = (items: SourceItem[]): OutlineNode[] =>
    items.flatMap(({ item, dest: from, page: source, children: inside }) => {
      const children = walk(inside);
      const page = source && copy.target(source);
      const dest = from && page ? movedDest(copy, from, page) : children.find((child) => child.dest)?.dest;
      // Los que abren una web o no llevan a nada, solo si no falta ninguna página: no se sabe de cuál son.
      if (!dest && !children.length && (from || !complete)) return [];
      const action = !from && !dest ? item.get(name("A")) : undefined;
      const count = item.lookup(name("Count"));
      return {
        title: PDFHexString.fromText(textOf(item.lookup(name("Title")))),
        dest,
        action: action && copy.copier.copy(action),
        children,
        open: count instanceof PDFNumber && count.asNumber() > 0,
        look: ["C", "F"].flatMap((key): [PDFName, PDFObject][] => {
          const value = item.get(name(key));
          return value ? [[name(key), copy.copier.copy(value)]] : [];
        }),
      };
    });
  return walk(sourceOutline(copy.src));
}

/** Escribe los marcadores del documento (los que hubiera se sustituyen). */
export function writeOutline(doc: PDFDocument, nodes: OutlineNode[]): void {
  if (!nodes.length) return;
  const ctx = doc.context;
  const level = (into: PDFDict, parent: PDFRef, items: OutlineNode[]): number => {
    const refs = items.map(() => ctx.nextRef());
    let shown = items.length;
    items.forEach((item, i) => {
      const dict = PDFDict.withContext(ctx);
      dict.set(name("Title"), item.title);
      dict.set(name("Parent"), parent);
      if (item.dest) dict.set(name("Dest"), item.dest);
      else if (item.action) dict.set(name("A"), item.action);
      for (const [key, value] of item.look) dict.set(key, value);
      if (i > 0) dict.set(name("Prev"), refs[i - 1]);
      if (i < items.length - 1) dict.set(name("Next"), refs[i + 1]);
      if (item.children.length) {
        const inside = level(dict, refs[i], item.children);
        // Con signo menos, el capítulo sale plegado.
        dict.set(name("Count"), PDFNumber.of(item.open ? inside : -inside));
        if (item.open) shown += inside;
      }
      ctx.assign(refs[i], dict);
    });
    into.set(name("First"), refs[0]);
    into.set(name("Last"), refs[refs.length - 1]);
    return shown;
  };
  const root = PDFDict.withContext(ctx);
  const ref = ctx.nextRef();
  root.set(name("Type"), name("Outlines"));
  root.set(name("Count"), PDFNumber.of(level(root, ref, nodes)));
  ctx.assign(ref, root);
  doc.catalog.set(name("Outlines"), ref);
}

// ---------------------------------------------------------------- capas

/** Las capas copiadas, con su estado: sin esto las ocultas (un borrador, una marca de agua solo de pantalla) se ven. */
export function keepLayers(copy: Pick<PageCopy, "src" | "out" | "copier" | "target">): void {
  const source = dictAt(copy.src.catalog, "OCProperties");
  const layers = refsOf(arrayAt(source, "OCGs")).flatMap((ref) => copy.target(ref) ?? []);
  if (!source || !layers.length) return;
  const ctx = copy.out.context;
  const list = () => PDFArray.withContext(ctx);
  let props = dictAt(copy.out.catalog, "OCProperties");
  if (!props) {
    props = PDFDict.withContext(ctx);
    props.set(name("OCGs"), list());
    props.set(name("D"), PDFDict.withContext(ctx));
    copy.out.catalog.set(name("OCProperties"), props);
  }
  const into = dictAt(props, "D")!;
  const push = (dict: PDFDict, key: string, items: PDFObject[]) => {
    if (!items.length) return;
    if (!arrayAt(dict, key)) dict.set(name(key), list());
    items.forEach((item) => arrayAt(dict, key)!.push(item));
  };
  const moved = (array: PDFArray | undefined) => refsOf(array).flatMap((ref) => copy.target(ref) ?? []);
  const asArray = (items: PDFObject[]) => {
    const array = list();
    items.forEach((item) => array.push(item));
    return array;
  };
  push(props, "OCGs", layers);

  const from = dictAt(source, "D");
  const on = new Set(moved(arrayAt(from, "ON")));
  // El estado de partida puede ser «todas ocultas menos estas»; al juntar varios documentos solo cabe la lista de ocultas.
  const off =
    from?.lookup(name("BaseState")) === name("OFF")
      ? layers.filter((ref) => !on.has(ref))
      : moved(arrayAt(from, "OFF"));
  push(into, "OFF", off);
  push(into, "Locked", moved(arrayAt(from, "Locked")));
  // Orden del panel de capas: listas dentro de listas, con un rótulo delante.
  const order = (array: PDFArray | undefined, depth: number): PDFObject[] => {
    const items: PDFObject[] = [];
    for (let i = 0; array && i < array.size() && depth < MAX_DEPTH; i += 1) {
      const raw = array.get(i);
      const value = array.lookup(i);
      if (value instanceof PDFArray) {
        const inside = order(value, depth + 1);
        if (inside.some((item) => !isText(item))) items.push(asArray(inside));
      } else if (raw instanceof PDFRef && copy.target(raw)) items.push(copy.target(raw)!);
      else if (isText(value)) items.push(copy.copier.copy(value));
    }
    return items;
  };
  push(into, "Order", order(arrayAt(from, "Order"), 0));
  const groups = arrayAt(from, "RBGroups");
  for (let i = 0; groups && i < groups.size(); i += 1) {
    const group = groups.lookup(i);
    const refs = group instanceof PDFArray ? moved(group) : [];
    if (refs.length > 1) push(into, "RBGroups", [asArray(refs)]);
  }
  // Qué capas cambian solas al ver, imprimir o exportar.
  const usage = arrayAt(from, "AS");
  for (let i = 0; usage && i < usage.size(); i += 1) {
    const rule = usage.lookup(i);
    const refs = rule instanceof PDFDict ? moved(arrayAt(rule, "OCGs")) : [];
    if (!(rule instanceof PDFDict) || !refs.length) continue;
    const dict = PDFDict.withContext(ctx);
    for (const key of ["Event", "Category"]) {
      const value = rule.get(name(key));
      if (value) dict.set(name(key), copy.copier.copy(value));
    }
    dict.set(name("OCGs"), asArray(refs));
    push(into, "AS", [dict]);
  }
}

// ---------------------------------------------------------------- numeración

interface Label {
  style?: PDFObject;
  prefix: string;
  number: number;
}

/** Número que lleva cada página en el original («iii», «A-2»), si no es sin más su posición. */
const pageLabels = once((doc): Label[] | undefined => {
  const ranges = treeLeaves(dictAt(doc.catalog, "PageLabels"), "Nums")
    .flatMap(([key, raw]) => {
      const dict = raw instanceof PDFRef ? doc.context.lookup(raw) : raw;
      return key instanceof PDFNumber && dict instanceof PDFDict ? [{ from: key.asNumber(), dict }] : [];
    })
    .sort((a, b) => a.from - b.from);
  if (!ranges.length) return undefined;
  const labels: Label[] = [];
  let at = -1;
  for (let i = 0; i < doc.getPageCount(); i += 1) {
    while (at + 1 < ranges.length && ranges[at + 1].from <= i) at += 1;
    const range = ranges[at];
    const start = range?.dict.lookup(name("St"));
    labels.push({
      style: range ? range.dict.lookup(name("S")) : name("D"),
      prefix: textOf(range?.dict.lookup(name("P"))),
      number: (start instanceof PDFNumber ? start.asNumber() : 1) + i - (range?.from ?? 0),
    });
  }
  return labels.every((label, i) => label.style === name("D") && !label.prefix && label.number === i + 1)
    ? undefined
    : labels;
});

function keepLabels(copy: PageCopy): void {
  const labels = pageLabels(copy.src);
  if (!labels) return;
  const ctx = copy.out.context;
  const nums = PDFArray.withContext(ctx);
  let last: Label | undefined;
  copy.indices.forEach((index, i) => {
    const label = labels[index];
    const follows =
      last && label.style === last.style && label.prefix === last.prefix && label.number === last.number + 1;
    last = label;
    if (follows) return;
    const dict = PDFDict.withContext(ctx);
    if (label.style) {
      dict.set(name("S"), copy.copier.copy(label.style));
      dict.set(name("St"), PDFNumber.of(label.number));
    }
    if (label.prefix) dict.set(name("P"), PDFHexString.fromText(label.prefix));
    nums.push(PDFNumber.of(i));
    nums.push(dict);
  });
  const root = PDFDict.withContext(ctx);
  root.set(name("Nums"), nums);
  copy.out.catalog.set(name("PageLabels"), root);
}

// ---------------------------------------------------------------- adjuntos y guiones

/** Añade a un árbol de nombres del documento nuevo las entradas del original; las que se llaman igual se numeran. */
function appendNames(copy: PageCopy, kind: "EmbeddedFiles" | "JavaScript"): void {
  const entries = treeLeaves(dictAt(dictAt(copy.src.catalog, "Names"), kind), "Names");
  if (!entries.length) return;
  const ctx = copy.out.context;
  let names = dictAt(copy.out.catalog, "Names");
  if (!names) {
    names = PDFDict.withContext(ctx);
    copy.out.catalog.set(name("Names"), names);
  }
  const all = new Map(treeLeaves(dictAt(names, kind), "Names").map(([key, value]) => [textOf(key), value]));
  for (const [key, value] of entries) {
    const title = textOf(key);
    let unique = title;
    for (let n = 2; all.has(unique); n += 1) unique = `${title} (${n})`;
    all.set(unique, copy.copier.copy(value));
  }
  const list = PDFArray.withContext(ctx);
  for (const key of [...all.keys()].sort()) {
    list.push(PDFHexString.fromText(key));
    list.push(all.get(key)!);
  }
  const tree = PDFDict.withContext(ctx);
  tree.set(name("Names"), list);
  names.set(name(kind), tree);
}

/** Archivos adjuntos del documento (no los que cuelgan de una página como anotación). */
export function attachmentCount(doc: PDFDocument): number {
  return treeLeaves(dictAt(dictAt(doc.catalog, "Names"), "EmbeddedFiles"), "Names").length;
}

export function keepAttachments(copy: PageCopy): void {
  if (!attachmentCount(copy.src)) return;
  appendNames(copy, "EmbeddedFiles");
  // Los que declaran qué relación tienen con el documento (la factura electrónica de un Factur-X).
  const related = refsOf(arrayAt(copy.src.catalog, "AF"));
  if (!related.length) return;
  if (!arrayAt(copy.out.catalog, "AF")) copy.out.catalog.set(name("AF"), PDFArray.withContext(copy.out.context));
  const list = arrayAt(copy.out.catalog, "AF")!;
  related.forEach((ref) => list.push(copy.copier.copy(ref)));
}

// ---------------------------------------------------------------- todo junto

/** Título, autor y demás datos, idioma y forma de abrirse. No se copia XMP: declara normas (PDF/A) que la copia no cumple. */
function keepProperties(copy: PageCopy): void {
  const { src, out, copier } = copy;
  const infoRef = src.context.trailerInfo.Info;
  const info = infoRef instanceof PDFRef ? src.context.lookup(infoRef) : infoRef;
  if (info instanceof PDFDict) {
    const dict = PDFDict.withContext(out.context);
    for (const [key] of info.entries()) {
      const value = info.lookup(key);
      if ((isText(value) || value instanceof PDFName) && !key.decodeText().startsWith("GTS_PDF"))
        dict.set(key, copier.copy(value));
    }
    out.context.trailerInfo.Info = out.context.register(dict);
  }
  for (const key of ["Lang", "PageLayout", "OutputIntents"]) {
    const value = src.catalog.get(name(key));
    if (value) out.catalog.set(name(key), copier.copy(value));
  }
  const viewer = dictAt(src.catalog, "ViewerPreferences");
  if (viewer) {
    const dict = copier.copy(viewer) as PDFDict;
    dict.delete(name("PrintPageRange")); // posiciones del original
    out.catalog.set(name("ViewerPreferences"), dict);
  }
  const mode = src.catalog.lookup(name("PageMode"));
  const panel = { UseOutlines: "Outlines", UseOC: "OCProperties" }[mode instanceof PDFName ? mode.decodeText() : ""];
  if (panel && out.catalog.has(name(panel))) out.catalog.set(name("PageMode"), mode!);
}

export interface KeepOptions {
  /** Numeración propia de las páginas: no, si las hojas del resultado ya no son las del original. */
  labels?: boolean;
  /** Archivos adjuntos: se quedan en el documento completo y no en un trozo, que podría enviarse sin saber que van dentro. */
  attachments?: boolean;
}

/** El resultado sigue siendo el documento original con otras páginas: conserva lo que le quede de lo suyo. */
export function keepDocument(copy: PageCopy, { labels = true, attachments = false }: KeepOptions = {}): void {
  writeOutline(copy.out, copyOutline(copy));
  if (labels) keepLabels(copy);
  if (attachments) keepAttachments(copy);
  // Funciones de los campos calculados.
  if (copy.out.catalog.has(name("AcroForm"))) appendNames(copy, "JavaScript");
  keepProperties(copy);
}

/** Idioma del conjunto de varios documentos, si todos dicen el mismo. */
export function keepSharedLanguage(copies: PageCopy[]): void {
  const languages = new Set(copies.map((copy) => textOf(copy.src.catalog.lookup(name("Lang"))).toLowerCase()));
  const first = copies[0]?.src.catalog.lookup(name("Lang"));
  if (languages.size === 1 && isText(first) && textOf(first))
    copies[0].out.catalog.set(name("Lang"), PDFString.of(textOf(first)));
}
