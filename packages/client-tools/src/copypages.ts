// Copia de páginas entre documentos (D-277). `copyPages` de pdf-lib sigue los enlaces internos y los campos de formulario: se
// llevaba entera cualquier página a la que apuntara una copiada (una página «eliminada» seguía dentro del archivo) y los
// enlaces a páginas conservadas acababan en un duplicado. Aquí las páginas que no se copian son null y las que sí, la suya.
import {
  PDFArray,
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFNull,
  PDFObjectCopier,
  PDFPage,
  PDFRef,
  type PDFEmbeddedPage,
  type PDFObject,
} from "@cantoo/pdf-lib";

import { directLinks, keepLayers } from "./documento";
import { structureRefs } from "./etiquetas";
import { arrayAt, dictAt, name, textOf, type EmbeddedPages, type PageCopy } from "./objetos";

function annotRefs(page: PDFPage): PDFRef[] {
  const annots = page.node.Annots();
  return annots ? annots.asArray().filter((a): a is PDFRef => a instanceof PDFRef) : [];
}

function copierFor(out: PDFDocument, src: PDFDocument) {
  const copier = PDFObjectCopier.for(src.context, out.context);
  const inner = copier as unknown as {
    traversedObjects: Map<PDFObject, PDFObject>;
    copyPDFIndirectObject: (ref: PDFRef) => PDFObject;
  };
  const seen = inner.traversedObjects;
  // Un enlace puede llevar a un elemento de la estructura (PDF 2.0): seguirlo traería la estructura entera, con los textos
  // de las páginas que se quitan. Se le reserva un sitio, que ocupa `keepStructure` si ese elemento se queda.
  const elements = structureRefs(src);
  const copyRef = inner.copyPDFIndirectObject;
  if (elements.size)
    inner.copyPDFIndirectObject = (ref) => {
      if (elements.has(ref) && !seen.has(ref)) seen.set(ref, out.context.nextRef());
      return copyRef(ref);
    };
  const target = (ref: PDFRef) => {
    const to = seen.get(ref);
    return to instanceof PDFRef ? to : undefined;
  };
  return { copier, seen, target, copied: () => seen.values() };
}

/** Las anotaciones de cada página. Para sacar muchos trozos del mismo documento se piden una vez y se dan a `copyPages`. */
export const annotsByPage = (src: PDFDocument): PDFRef[][] => src.getPages().map(annotRefs);

/** Las páginas `indices` de `src` como páginas de `out`, sin colocarlas todavía (`out.addPage`). */
export async function copyPages(
  out: PDFDocument,
  src: PDFDocument,
  indices: number[],
  annots = annotsByPage(src),
): Promise<PageCopy> {
  await src.flush();
  const { copier, seen, target, copied } = copierFor(out, src);
  const kept = new Set(indices);
  const pages = src.getPages();
  const keptAnnots = new Set(indices.flatMap((i) => annots[i]));
  pages.forEach((page, i) => {
    if (kept.has(i)) {
      if (!seen.has(page.ref)) seen.set(page.ref, out.context.nextRef());
      return;
    }
    seen.set(page.ref, PDFNull);
    // Los campos de las páginas que se quitan (un campo puede estar en varias) no viajan con los de las que se quedan.
    for (const ref of annots[i]) if (!keptAnnots.has(ref)) seen.set(ref, PDFNull);
  });
  const used = new Set<number>();
  const nodes = indices.map((i) => {
    const node = copier.copy(pages[i].node);
    // La misma página dos veces: la primera es el destino de los enlaces.
    const ref = used.has(i) ? out.context.nextRef() : (seen.get(pages[i].ref) as PDFRef);
    used.add(i);
    out.context.assign(ref, node);
    return PDFPage.of(node, ref, out);
  });
  const copy: PageCopy = { src, out, copier, pages: nodes, indices, target, copied };
  keepForm(copy);
  directLinks(copy);
  keepLayers(copy);
  return copy;
}

/** Añade a `out` las páginas `indices` de `src`, con sus enlaces entre ellas, sus campos de formulario y sus capas. */
export async function addPages(
  out: PDFDocument,
  src: PDFDocument,
  indices: number[],
  annots?: PDFRef[][],
): Promise<PageCopy> {
  const copy = await copyPages(out, src, indices, annots);
  copy.pages.forEach((page) => out.addPage(page));
  return copy;
}

/**
 * Las páginas de `src` como dibujos que se colocan en las hojas de `out`. Solo viaja lo que se pinta: con `embedPages` a
 * secas, los comentarios y los campos quedaban dentro del archivo sin verse, y las capas ocultas se veían (D-377).
 */
export async function embedPages(out: PDFDocument, src: PDFDocument): Promise<EmbeddedPages> {
  await src.flush();
  const { copier, target, copied } = copierFor(out, src);
  const pages = src.getPages();
  const nodes = pages.map((page) => {
    // Una página sin contenido (en blanco de verdad, sin /Contents) no se puede incrustar: se le da uno vacío (D-318).
    if (!page.node.Contents()) page.pushOperators();
    const leaf = page.node.clone();
    for (const key of ["Annots", "AA", "B", "Metadata", "PieceInfo", "Thumb"]) leaf.delete(name(key));
    return PDFPage.of(copier.copy(leaf) as typeof leaf, out.context.nextRef(), out);
  });
  keepLayers({ src, out, copier, target });
  const boxes = pages.map((page) => {
    const box = page.getCropBox();
    return { left: box.x, bottom: box.y, right: box.x + box.width, top: box.y + box.height };
  });
  return { copier, target, copied, pages: await out.embedPages(nodes, boxes) };
}

export async function embedAll(out: PDFDocument, src: PDFDocument): Promise<PDFEmbeddedPage[]> {
  return (await embedPages(out, src)).pages;
}

/** Añade a los recursos comunes de los formularios (sus letras) los que falten. */
function mergeResources(into: PDFDict, from: PDFDict): void {
  for (const [key, value] of from.entries()) {
    const inner = from.lookup(key);
    const mine = into.lookup(key);
    if (mine instanceof PDFDict && inner instanceof PDFDict) {
      for (const [k, v] of inner.entries()) if (!mine.has(k)) mine.set(k, v);
    } else if (!into.has(key)) into.set(key, value);
  }
}

/** Los campos que se han copiado se apuntan en el AcroForm del resultado: sin él dejan de poder rellenarse. */
function keepForm({ out, src, copier, pages, target }: PageCopy): void {
  const source = dictAt(src.catalog, "AcroForm");
  if (!source) return;
  const roots = new Map<PDFRef, PDFDict>();
  for (const page of pages) {
    for (const ref of annotRefs(page)) {
      let current = ref;
      let dict = out.context.lookupMaybe(ref, PDFDict);
      if (!dict || dict.get(name("Subtype")) !== name("Widget")) continue;
      for (let depth = 0; depth < 32; depth += 1) {
        const kids = dict.lookupMaybe(name("Kids"), PDFArray);
        if (kids) dict.set(name("Kids"), out.context.obj(kids.asArray().filter((k) => k !== PDFNull)));
        const parent: PDFObject | undefined = dict.get(name("Parent"));
        const up: PDFDict | undefined = parent instanceof PDFRef ? out.context.lookupMaybe(parent, PDFDict) : undefined;
        if (!(parent instanceof PDFRef) || !up) break;
        current = parent;
        dict = up;
      }
      roots.set(current, dict);
    }
  }
  if (!roots.size) return;
  let form = dictAt(out.catalog, "AcroForm");
  if (form) {
    // Segundo formulario del mismo resultado: trae las letras que falten, y lo que valía para todos sus campos (la letra y
    // la alineación) se escribe en cada uno, porque el conjunto ya tiene lo del primero.
    const [mine, theirs] = [dictAt(form, "DR"), dictAt(source, "DR")];
    if (theirs) {
      const copied = copier.copy(theirs) as PDFDict;
      if (mine) mergeResources(mine, copied);
      else form.set(name("DR"), copied);
    }
    for (const key of ["DA", "Q"]) {
      const value = source.get(name(key));
      if (value) for (const [, dict] of roots) if (!dict.has(name(key))) dict.set(name(key), copier.copy(value));
    }
    const needs = source.lookup(name("NeedAppearances"));
    if (String(needs) === "true") form.set(name("NeedAppearances"), copier.copy(needs!));
  } else {
    form = out.context.obj({ Fields: [] }) as PDFDict;
    for (const key of ["DR", "DA", "Q", "NeedAppearances"]) {
      const value = source.get(name(key));
      if (value) form.set(name(key), copier.copy(value));
    }
    out.catalog.set(name("AcroForm"), out.context.register(form));
  }
  const fields = form.lookup(name("Fields"), PDFArray);
  const titleOf = (dict: PDFDict) => textOf(dict.lookup(name("T")));
  const taken = new Set(
    fields.asArray().map((f) => (f instanceof PDFRef ? titleOf(out.context.lookup(f, PDFDict)) : "")),
  );
  for (const [ref, dict] of roots) {
    if (fields.asArray().includes(ref)) continue;
    // Dos documentos con un campo del mismo nombre: serían uno solo y compartirían el valor.
    const title = titleOf(dict);
    let unique = title;
    for (let n = 2; title && taken.has(unique); n += 1) unique = `${title} (${n})`;
    if (unique !== title) dict.set(name("T"), PDFHexString.fromText(unique));
    taken.add(unique);
    fields.push(ref);
  }
  // En qué orden se calculan los campos: sin él, un total deja de sumarse.
  const order = arrayAt(source, "CO");
  const kept = (order?.asArray() ?? []).flatMap((ref) => (ref instanceof PDFRef ? (target(ref) ?? []) : []));
  if (kept.length) {
    if (!arrayAt(form, "CO")) form.set(name("CO"), PDFArray.withContext(out.context));
    kept.forEach((ref) => arrayAt(form, "CO")!.push(ref));
  }
}
