// Copia de páginas entre documentos (D-277). `copyPages` de pdf-lib sigue los enlaces internos y los campos de formulario: se
// llevaba entera cualquier página a la que apuntara una copiada (una página «eliminada» seguía dentro del archivo) y los
// enlaces a páginas conservadas acababan en un duplicado. Aquí las páginas que no se copian son null y las que sí, la suya.
import {
  PDFArray,
  PDFDict,
  PDFDocument,
  PDFName,
  PDFNull,
  PDFObjectCopier,
  PDFPage,
  PDFRef,
  PDFString,
  type PDFObject,
} from "@cantoo/pdf-lib";

const name = (n: string) => PDFName.of(n);

function annotRefs(page: PDFPage): PDFRef[] {
  const annots = page.node.Annots();
  return annots ? annots.asArray().filter((a): a is PDFRef => a instanceof PDFRef) : [];
}

/** Añade a `out` las páginas `indices` de `src`, con sus enlaces entre ellas y sus campos de formulario. */
export async function addPages(out: PDFDocument, src: PDFDocument, indices: number[]): Promise<PDFPage[]> {
  await src.flush();
  const copier = PDFObjectCopier.for(src.context, out.context);
  const seen = (copier as unknown as { traversedObjects: Map<PDFObject, PDFObject> }).traversedObjects;
  const kept = new Set(indices);
  const pages = src.getPages();
  const keptAnnots = new Set(indices.flatMap((i) => annotRefs(pages[i])));
  pages.forEach((page, i) => {
    if (kept.has(i)) {
      if (!seen.has(page.ref)) seen.set(page.ref, out.context.nextRef());
      return;
    }
    seen.set(page.ref, PDFNull);
    // Los campos de las páginas que se quitan (un campo puede estar en varias) no viajan con los de las que se quedan.
    for (const ref of annotRefs(page)) if (!keptAnnots.has(ref)) seen.set(ref, PDFNull);
  });
  const used = new Set<number>();
  const copied = indices.map((i) => {
    const node = copier.copy(pages[i].node);
    // La misma página dos veces: la primera es el destino de los enlaces.
    const ref = used.has(i) ? out.context.nextRef() : (seen.get(pages[i].ref) as PDFRef);
    used.add(i);
    out.context.assign(ref, node);
    return PDFPage.of(node, ref, out);
  });
  copied.forEach((page) => out.addPage(page));
  keepForm(out, src, copier, copied);
  return copied;
}

/** Los campos que se han copiado se apuntan en el AcroForm del resultado: sin él dejan de poder rellenarse. */
function keepForm(out: PDFDocument, src: PDFDocument, copier: PDFObjectCopier, pages: PDFPage[]): void {
  const source = src.catalog.lookupMaybe(name("AcroForm"), PDFDict);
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
  let form = out.catalog.lookupMaybe(name("AcroForm"), PDFDict);
  if (!form) {
    form = out.context.obj({ Fields: [] }) as PDFDict;
    for (const key of ["DR", "DA", "Q", "NeedAppearances"]) {
      const value = source.get(name(key));
      if (value) form.set(name(key), copier.copy(value));
    }
    out.catalog.set(name("AcroForm"), out.context.register(form));
  }
  const fields = form.lookup(name("Fields"), PDFArray);
  const titleOf = (dict: PDFDict) => {
    const t = dict.get(name("T"));
    return t && "decodeText" in t ? (t as PDFString).decodeText() : "";
  };
  const taken = new Set(
    fields.asArray().map((f) => (f instanceof PDFRef ? titleOf(out.context.lookup(f, PDFDict)) : "")),
  );
  for (const [ref, dict] of roots) {
    if (fields.asArray().includes(ref)) continue;
    // Dos documentos con un campo del mismo nombre: serían uno solo y compartirían el valor.
    const title = titleOf(dict);
    let unique = title;
    for (let n = 2; title && taken.has(unique); n += 1) unique = `${title} (${n})`;
    if (unique !== title) dict.set(name("T"), PDFString.of(unique));
    taken.add(unique);
    fields.push(ref);
  }
}
