// Etiquetas de accesibilidad (D-384): el árbol que dice a un lector de pantalla qué es cada cosa (título, lista, tabla, imagen con
// su descripción) y en qué orden se lee. Al copiar páginas se rehace con lo que se queda: seguir las referencias del original
// traería el árbol entero, con las descripciones y los textos de las páginas que se han quitado.
import {
  PDFArray,
  PDFBool,
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFName,
  PDFNull,
  PDFNumber,
  PDFOperator,
  PDFOperatorNames,
  PDFRef,
  PDFStream,
  type PDFObject,
  type PDFPage,
} from "@cantoo/pdf-lib";

import { arrayAt, dictAt, isText, name, once, textOf, type PageCopy } from "./objetos";

/** Niveles que se siguen: un archivo dañado puede encadenarlos sin fin. */
const MAX_DEPTH = 500;
/** Trozos marcados que se admiten en una página: la lista de la que cuelgan tiene un hueco por número. */
const MAX_MCID = 1_000_000;
/** Lo que dice de sí mismo un elemento y puede hablar de una página que ya no está. */
const TEXTS = ["ActualText", "Alt", "E"];

/** Un elemento de la estructura del original. */
interface Element {
  dict: PDFDict;
  ref?: PDFRef;
  parent?: Element;
  /** Páginas en las que tiene contenido, si lleva alguno de `TEXTS`. */
  pages?: Set<number>;
}

/** Lo que cuelga de un elemento en una página: un trozo de su contenido, un enlace o campo, o nada (una celda vacía). */
interface Item {
  element: Element;
  order: number;
  page?: number;
  mcid?: number;
  /** El trozo no está en la página, sino en un dibujo que usa. */
  drawing?: PDFRef;
  object?: PDFRef;
}

interface Structure {
  /** Por página y, dentro de ella, en el orden de lectura. */
  pages: Item[][];
  elements: Map<PDFRef, Element>;
}

const numberAt = (dict: PDFDict, key: string): number | undefined => {
  const value = dict.lookup(name(key));
  return value instanceof PDFNumber ? value.asNumber() : undefined;
};

const refAt = (dict: PDFDict, key: string): PDFRef | undefined => {
  const value = dict.get(name(key));
  return value instanceof PDFRef ? value : undefined;
};

const nameAt = (dict: PDFDict | undefined, key: string): string => {
  const value = dict?.lookup(name(key));
  return value instanceof PDFName ? value.decodeText() : "";
};

const structure = once((doc): Structure | undefined => {
  const root = dictAt(doc.catalog, "StructTreeRoot");
  if (!root) return undefined;
  const pages = doc.getPages();
  const pageAt = new Map(pages.map((page, i) => [page.ref, i]));
  const annotAt = new Map<PDFObject, number>();
  pages.forEach((page, i) =>
    arrayAt(page.node, "Annots")
      ?.asArray()
      .forEach((ref) => annotAt.set(ref, i)),
  );
  const items: Item[] = [];
  const elements = new Map<PDFRef, Element>();
  const seen = new Set<PDFDict>();
  const pageOf = (dict: PDFDict) => pageAt.get(refAt(dict, "Pg")!);
  /** Los que no se sabe en qué página van, porque no tienen contenido. */
  let waiting: number[] = [];

  const kidsOf = (dict: PDFDict): PDFObject[] => {
    const kids = dict.get(name("K"));
    const list = kids instanceof PDFRef ? doc.context.lookup(kids) : kids;
    return list instanceof PDFArray ? list.asArray() : kids ? [kids] : [];
  };
  const add = (item: Omit<Item, "order">) => {
    if (item.page === undefined) waiting.push(items.length);
    items.push({ ...item, order: items.length });
  };
  const walk = (kids: PDFObject[], parent: Element | undefined, page: number | undefined, depth: number) => {
    for (const raw of kids) {
      const kid = raw instanceof PDFRef ? doc.context.lookup(raw) : raw;
      if (kid instanceof PDFNumber) {
        if (parent && page !== undefined) add({ element: parent, page, mcid: kid.asNumber() });
        continue;
      }
      if (!(kid instanceof PDFDict) || seen.has(kid)) continue;
      const type = nameAt(kid, "Type");
      if (type === "MCR" || type === "OBJR") {
        const object = refAt(kid, "Obj");
        const at = (object && annotAt.get(object)) ?? pageOf(kid) ?? page;
        if (!parent || at === undefined) continue;
        if (type === "MCR") add({ element: parent, page: at, mcid: numberAt(kid, "MCID"), drawing: refAt(kid, "Stm") });
        else if (object) add({ element: parent, page: at, object });
        continue;
      }
      if (depth >= MAX_DEPTH) continue;
      seen.add(kid);
      const element: Element = { dict: kid, parent, ref: raw instanceof PDFRef ? raw : undefined };
      if (element.ref) elements.set(element.ref, element);
      const first = items.length;
      const own = pageOf(kid);
      walk(kidsOf(kid), element, own ?? page, depth + 1);
      if (items.length === first) add({ element, page: own });
      else settle(first);
      if (TEXTS.some((key) => kid.has(name(key))))
        element.pages = new Set(items.slice(first).flatMap((item) => item.page ?? []));
    }
  };
  /** Los elementos vacíos de este tramo van con lo que tienen al lado, si algo de él tiene página. */
  const settle = (first: number) => {
    const from = waiting.findLastIndex((i) => i < first) + 1;
    if (from === waiting.length || waiting.length - from === items.length - first) return;
    for (const i of waiting.slice(from))
      items[i].page = i > first ? items[i - 1].page : items.slice(first).find((item) => item.page !== undefined)!.page;
    waiting = waiting.slice(0, from);
  };
  walk(kidsOf(root), undefined, undefined, 0);
  settle(0);
  const byPage: Item[][] = pages.map(() => []);
  for (const item of items) if (item.page !== undefined) byPage[item.page].push(item);
  return { pages: byPage, elements };
});

const NO_ELEMENTS = new Map<PDFRef, never>();

/** Los elementos de la estructura del original, para no traerlos al copiar otra cosa que los nombre. */
export function structureRefs(doc: PDFDocument): Pick<ReadonlyMap<PDFRef, unknown>, "has" | "size"> {
  return structure(doc)?.elements ?? NO_ELEMENTS;
}

// ---------------------------------------------------------------- lo que dibujamos nosotros

/** Un elemento de una página que no viene de ningún original: la portada o el índice que añade Unir PDF. */
export interface OwnElement {
  role: string;
  mcid?: number;
  link?: PDFRef;
  kids?: OwnElement[];
}

/** Lo que se dibuje dentro lleva ese número en la página, para poder etiquetarlo. */
export function marked(page: PDFPage, role: string, mcid: number, draw: () => void): void {
  page.pushOperators(PDFOperator.of(PDFOperatorNames.BeginMarkedContentSequence, [name(role), `<</MCID ${mcid}>>`]));
  draw();
  page.pushOperators(PDFOperator.of(PDFOperatorNames.EndMarkedContent));
}

/** Lo que se dibuje dentro no es parte del texto (un nombre repetido en cada página): los lectores de pantalla se lo saltan. */
export function decoration(page: PDFPage, draw: () => void): void {
  page.pushOperators(PDFOperator.of(PDFOperatorNames.BeginMarkedContent, [name("Artifact")]));
  draw();
  page.pushOperators(PDFOperator.of(PDFOperatorNames.EndMarkedContent));
}

// ---------------------------------------------------------------- copia

/** Un elemento en el documento nuevo. */
interface Node {
  element: Element;
  ref: PDFRef;
  parent?: Node;
  page?: PDFRef;
  kids: PDFObject[];
}

interface Sheet {
  page: PDFPage;
  copy?: PageCopy;
  index: number;
  own?: OwnElement[];
}

/** El tipo de verdad de un elemento: los programas usan nombres propios («Título del informe») y dicen a cuál equivalen. */
function standardRole(map: PDFDict | undefined, role: string): string {
  let current = role;
  for (let n = 0; n < 32; n += 1) {
    const next = nameAt(map, current);
    if (!next || next === current) break;
    current = next;
  }
  return current;
}

const bytesKey = (value: PDFObject | undefined): string =>
  isText(value) ? Array.from(value.asBytes(), (byte) => String.fromCharCode(byte)).join("") : "";

const hexString = (key: string) =>
  PDFHexString.of(Array.from(key, (c) => c.charCodeAt(0).toString(16).padStart(2, "0")).join(""));

/** Un nombre que no se haya usado ya: el mismo, o con un número detrás. */
function unused(wanted: string, taken: (candidate: string) => boolean): string {
  let candidate = wanted;
  for (let n = 2; taken(candidate); n += 1) candidate = `${wanted}_${n}`;
  return candidate;
}

/** Los números que enlazan cada página, enlace o dibujo con sus etiquetas eran los del original: en la copia no valen. */
export function dropStructure(copy: PageCopy): void {
  for (const object of copy.copied()) {
    const dict = object instanceof PDFStream ? object.dict : object;
    if (!(dict instanceof PDFDict)) continue;
    dict.delete(name("StructParent"));
    dict.delete(name("StructParents"));
  }
}

/**
 * Las etiquetas de accesibilidad de las páginas copiadas a `out`, en el orden en que han quedado. Todos los originales tienen que
 * llevarlas: en un documento que dice estar etiquetado, un lector de pantalla se salta lo que no lo está. `own` son los
 * elementos de las páginas que se han añadido.
 */
export function keepStructure(out: PDFDocument, copies: PageCopy[], own = new Map<PDFPage, OwnElement[]>()): void {
  const ctx = out.context;
  copies.forEach(dropStructure);
  if (!copies.length || copies.some((copy) => !structure(copy.src))) return;

  const sheetOf = new Map<PDFRef, Sheet>();
  for (const [page, elements] of own) sheetOf.set(page.ref, { page, index: 0, own: elements });
  for (const copy of copies)
    copy.pages.forEach((page, i) => sheetOf.set(page.ref, { page, copy, index: copy.indices[i] }));
  // Tramos de páginas seguidas del mismo original: dentro de uno, lo que ocupa varias páginas sigue siendo una sola cosa.
  const runs: Sheet[][] = [];
  let last: Sheet | undefined;
  for (const page of out.getPages()) {
    const sheet = sheetOf.get(page.ref);
    if (!sheet) continue;
    if (last?.copy && last.copy === sheet.copy && sheet.index > last.index) runs[runs.length - 1].push(sheet);
    else runs.push([sheet]);
    last = sheet;
  }

  const rootRef = ctx.nextRef();
  const top: PDFRef[] = [];
  const parents: [number, PDFObject][] = [];
  const numbers = () => parents.length;
  const marks = new Map<PDFRef, PDFArray>();
  const taken = new Set<PDFRef>();
  const roles = new Map<string, string>();
  const classes = PDFDict.withContext(ctx);
  const ids = new Map<string, PDFRef>();
  const namespaces = new Set<PDFObject>();
  const named = new Map<PageCopy, { roles: Map<string, string>; classes: Map<string, string> }>();
  /** Elementos que envuelven un original entero: uno solo aunque sus páginas hayan cambiado de orden. */
  let whole = new Map<Element, Node>();
  const wrote: Node[] = [];

  /** Apunta de quién es un trozo de una página o de un dibujo; falso si ya tenía dueño. */
  const mark = (owner: PDFRef, mcid: number, node: () => PDFRef): boolean => {
    let list = marks.get(owner);
    if (!list) {
      const holder = ctx.lookup(owner);
      const dict = holder instanceof PDFStream ? holder.dict : holder;
      if (!(dict instanceof PDFDict)) return false;
      list = PDFArray.withContext(ctx);
      marks.set(owner, list);
      dict.set(name("StructParents"), PDFNumber.of(numbers()));
      parents.push([numbers(), ctx.register(list)]);
    }
    if (mcid < list.size() && list.get(mcid) !== PDFNull) return false;
    while (list.size() <= mcid) list.push(PDFNull);
    list.set(mcid, node());
    return true;
  };
  const markObject = (object: PDFRef, node: () => PDFRef): boolean => {
    const holder = ctx.lookup(object);
    const dict = holder instanceof PDFStream ? holder.dict : holder;
    if (!(dict instanceof PDFDict) || dict.has(name("StructParent"))) return false;
    dict.set(name("StructParent"), PDFNumber.of(numbers()));
    parents.push([numbers(), node()]);
    return true;
  };
  const reference = (type: "MCR" | "OBJR", entries: Record<string, PDFObject>): PDFDict => {
    const dict = PDFDict.withContext(ctx);
    dict.set(name("Type"), name(type));
    for (const [key, value] of Object.entries(entries)) dict.set(name(key), value);
    return dict;
  };
  const writeKids = (dict: PDFDict, kids: PDFObject[]) => {
    if (!kids.length) return;
    const list = PDFArray.withContext(ctx);
    kids.forEach((kid) => list.push(kid));
    dict.set(name("K"), kids.length === 1 ? kids[0] : list);
  };

  const writeOwn = (element: OwnElement, page: PDFPage, parent: PDFRef): PDFRef => {
    const ref = ctx.nextRef();
    const dict = reference("MCR", {});
    dict.set(name("Type"), name("StructElem"));
    dict.set(name("S"), name(element.role));
    dict.set(name("P"), parent);
    dict.set(name("Pg"), page.ref);
    const kids: PDFObject[] = [];
    if (element.mcid !== undefined && mark(page.ref, element.mcid, () => ref)) kids.push(PDFNumber.of(element.mcid));
    if (element.link && markObject(element.link, () => ref))
      kids.push(reference("OBJR", { Pg: page.ref, Obj: element.link }));
    for (const kid of element.kids ?? []) kids.push(writeOwn(kid, page, ref));
    writeKids(dict, kids);
    ctx.assign(ref, dict);
    return ref;
  };

  const several = copies.length > 1;
  const writeRun = (run: Sheet[], copy: PageCopy) => {
    const tree = structure(copy.src)!;
    const source = dictAt(copy.src.catalog, "StructTreeRoot");
    const roleMap = dictAt(source, "RoleMap");
    const kept = new Set(run.map((sheet) => sheet.index));
    const made = new Map(whole);
    const fresh: Node[] = [];
    const nodeFor = (element: Element): Node => {
      const known = made.get(element);
      if (known) return known;
      const parent = element.parent && nodeFor(element.parent);
      const reserved = element.ref && copy.target(element.ref);
      const ref = reserved && !taken.has(reserved) ? reserved : ctx.nextRef();
      taken.add(ref);
      const node: Node = { element, ref, parent, kids: [] };
      made.set(element, node);
      fresh.push(node);
      wrote.push(node);
      if (parent) parent.kids.push(ref);
      else top.push(ref);
      if (!parent && standardRole(roleMap, nameAt(element.dict, "S")) === "Document") whole.set(element, node);
      return node;
    };
    const items = run
      .flatMap((sheet) => tree.pages[sheet.index].map((item) => ({ item, sheet })))
      .sort((a, b) => a.item.order - b.item.order);
    for (const { item, sheet } of items) {
      const page = sheet.page.ref;
      if (item.object) {
        const object = copy.target(item.object);
        if (object && markObject(object, () => nodeFor(item.element).ref))
          nodeFor(item.element).kids.push(reference("OBJR", { Pg: page, Obj: object }));
      } else if (item.mcid !== undefined) {
        const { mcid } = item;
        if (!Number.isInteger(mcid) || mcid < 0 || mcid > MAX_MCID) continue;
        const drawing = item.drawing ? copy.target(item.drawing) : copy.drawings?.[sheet.index];
        if ((item.drawing && !drawing) || !mark(drawing ?? page, mcid, () => nodeFor(item.element).ref)) continue;
        const node = nodeFor(item.element);
        node.page ??= page;
        const value = PDFNumber.of(mcid);
        if (drawing) node.kids.push(reference("MCR", { Pg: page, Stm: drawing, MCID: value }));
        else node.kids.push(node.page === page ? value : reference("MCR", { Pg: page, MCID: value }));
      } else nodeFor(item.element);
    }

    let own = named.get(copy);
    if (!own) named.set(copy, (own = { roles: new Map(), classes: new Map() }));
    const { roles: ownRoles, classes: ownClasses } = own;
    /** El nombre propio de un tipo, distinto si otro documento ya usa el mismo para otra cosa. */
    const roleOf = (dict: PDFDict): string => {
      const role = nameAt(dict, "S") || "NonStruct";
      const standard = standardRole(roleMap, role);
      if (standard === role || dict.has(name("NS"))) return role;
      if (!ownRoles.has(role)) {
        const free = unused(role, (candidate) => roles.has(candidate) && roles.get(candidate) !== standard);
        roles.set(free, standard);
        ownRoles.set(role, free);
      }
      return ownRoles.get(role)!;
    };
    const sourceClasses = dictAt(source, "ClassMap");
    const classOf = (raw: PDFObject): PDFObject => {
      const value = raw instanceof PDFRef ? copy.src.context.lookup(raw) : raw;
      if (!(value instanceof PDFName)) return copy.copier.copy(raw);
      const wanted = value.decodeText();
      const attributes = sourceClasses?.get(value);
      if (!ownClasses.has(wanted) && attributes) {
        const free = unused(wanted, (candidate) => classes.has(name(candidate)));
        classes.set(name(free), copy.copier.copy(attributes));
        ownClasses.set(wanted, free);
      }
      return name(ownClasses.get(wanted) ?? wanted);
    };
    // Los identificadores no se pueden repetir: dos documentos de LibreOffice llaman igual a su primera nota al pie.
    const renamed = new Map<string, string>();
    for (const node of fresh) {
      const id = bytesKey(node.element.dict.lookup(name("ID")));
      if (!id) continue;
      const free = unused(id, (candidate) => ids.has(candidate));
      ids.set(free, node.ref);
      renamed.set(id, free);
    }
    const attributesOf = (raw: PDFObject): PDFObject => {
      const value = raw instanceof PDFRef ? copy.src.context.lookup(raw) : raw;
      if (value instanceof PDFArray) {
        const list = PDFArray.withContext(ctx);
        value.asArray().forEach((item) => list.push(attributesOf(item)));
        return list;
      }
      const headers = value instanceof PDFDict ? arrayAt(value, "Headers") : undefined;
      const box = copy.moved && value instanceof PDFDict && value.has(name("BBox"));
      if (!(value instanceof PDFDict) || (!headers && !box)) return copy.copier.copy(raw);
      const dict = PDFDict.withContext(ctx);
      for (const [key, entry] of value.entries()) {
        // La posición en la página ya no es esa, y una celda solo puede nombrar cabeceras que sigan estando.
        if (key === name("BBox") && box) continue;
        if (key !== name("Headers") || !headers) {
          dict.set(key, copy.copier.copy(entry));
          continue;
        }
        const list = PDFArray.withContext(ctx);
        for (let i = 0; i < headers.size(); i += 1) {
          const id = renamed.get(bytesKey(headers.lookup(i)));
          if (id !== undefined) list.push(hexString(id));
        }
        if (list.size()) dict.set(key, list);
      }
      return dict;
    };

    for (const { element, ref, parent, page } of fresh) {
      const from = element.dict;
      const dict = PDFDict.withContext(ctx);
      dict.set(name("Type"), name("StructElem"));
      dict.set(name("S"), name(roleOf(from)));
      dict.set(name("P"), parent?.ref ?? rootRef);
      if (page) dict.set(name("Pg"), page);
      const id = renamed.get(bytesKey(from.lookup(name("ID"))));
      if (id !== undefined) dict.set(name("ID"), hexString(id));
      const attributes = from.get(name("A"));
      if (attributes) dict.set(name("A"), attributesOf(attributes));
      const classNames = from.get(name("C"));
      const classList = classNames && arrayAt(from, "C");
      if (classList) {
        const list = PDFArray.withContext(ctx);
        classList.asArray().forEach((item) => list.push(classOf(item)));
        dict.set(name("C"), list);
      } else if (classNames) dict.set(name("C"), classOf(classNames));
      for (const key of ["R", "T", "Lang", "NS", "AF", "PhoneticAlphabet", "Phoneme"]) {
        const value = from.get(name(key));
        if (value) dict.set(name(key), copy.copier.copy(value));
      }
      const space = dict.get(name("NS"));
      if (space) namespaces.add(space);
      // Con parte de su contenido fuera, el texto que lo sustituye diría también lo que se ha quitado.
      const complete = !element.pages || [...element.pages].every((index) => kept.has(index));
      const picture = ["Figure", "Formula"].includes(standardRole(roleMap, nameAt(from, "S")));
      for (const key of TEXTS) {
        const value = from.get(name(key));
        if (value && (complete || (key === "Alt" && picture))) dict.set(name(key), copy.copier.copy(value));
      }
      const related = arrayAt(from, "Ref")
        ?.asArray()
        .flatMap((item) => (item instanceof PDFRef && made.get(tree.elements.get(item)!)?.ref) || []);
      if (related?.length) dict.set(name("Ref"), ctx.obj(related));
      // Al juntar documentos en varios idiomas, cada uno dice el suyo.
      const language = copy.src.catalog.lookup(name("Lang"));
      if (several && !parent && !dict.has(name("Lang")) && textOf(language))
        dict.set(name("Lang"), copy.copier.copy(language!));
      ctx.assign(ref, dict);
    }
  };

  let previous: PageCopy | undefined;
  for (const run of runs) {
    const { copy, page, own: elements } = run[0];
    if (copy !== previous) whole = new Map();
    previous = copy;
    if (copy) writeRun(run, copy);
    else for (const element of elements ?? []) top.push(writeOwn(element, page, rootRef));
  }
  if (!wrote.length) return;
  for (const node of wrote) writeKids(ctx.lookup(node.ref, PDFDict), node.kids);

  const root = PDFDict.withContext(ctx);
  root.set(name("Type"), name("StructTreeRoot"));
  // Si del árbol cuelga más de una cosa, todas dentro de un solo documento, como pide la norma.
  const groupRef = ctx.nextRef();
  if (top.length > 1) {
    const group = PDFDict.withContext(ctx);
    group.set(name("Type"), name("StructElem"));
    group.set(name("S"), name("Document"));
    group.set(name("P"), rootRef);
    writeKids(group, top);
    ctx.assign(groupRef, group);
    for (const ref of top) ctx.lookup(ref, PDFDict).set(name("P"), groupRef);
  }
  writeKids(root, top.length > 1 ? [groupRef] : top);
  const nums = PDFArray.withContext(ctx);
  for (const [key, value] of parents) {
    nums.push(PDFNumber.of(key));
    nums.push(value);
  }
  const parentTree = PDFDict.withContext(ctx);
  parentTree.set(name("Nums"), nums);
  root.set(name("ParentTree"), ctx.register(parentTree));
  root.set(name("ParentTreeNextKey"), PDFNumber.of(parents.length));
  if (roles.size) {
    const map = PDFDict.withContext(ctx);
    for (const [role, standard] of roles) map.set(name(role), name(standard));
    root.set(name("RoleMap"), map);
  }
  if (classes.keys().length) root.set(name("ClassMap"), classes);
  if (ids.size) {
    const list = PDFArray.withContext(ctx);
    for (const key of [...ids.keys()].sort((a, b) => (a < b ? -1 : 1))) {
      list.push(hexString(key));
      list.push(ids.get(key)!);
    }
    const tree = PDFDict.withContext(ctx);
    tree.set(name("Names"), list);
    root.set(name("IDTree"), ctx.register(tree));
  }
  if (namespaces.size) root.set(name("Namespaces"), ctx.obj([...namespaces]));
  ctx.assign(rootRef, root);
  out.catalog.set(name("StructTreeRoot"), rootRef);

  const info = PDFDict.withContext(ctx);
  const says = (copy: PageCopy, key: string) =>
    dictAt(copy.src.catalog, "MarkInfo")?.lookup(name(key)) === PDFBool.True;
  info.set(name("Marked"), copies.every((copy) => says(copy, "Marked")) ? PDFBool.True : PDFBool.False);
  if (copies.some((copy) => says(copy, "Suspects"))) info.set(name("Suspects"), PDFBool.True);
  out.catalog.set(name("MarkInfo"), info);
  // Para los títulos y los marcadores hace falta un idioma del conjunto, aunque cada documento diga el suyo.
  const language = copies[0].src.catalog.lookup(name("Lang"));
  if (!out.catalog.has(name("Lang")) && textOf(language))
    out.catalog.set(name("Lang"), copies[0].copier.copy(language!));
  for (const page of own.keys()) page.node.set(name("Tabs"), name("S"));
}
