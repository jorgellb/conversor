// Lectura de los objetos de un PDF con pdf-lib, y lo que se sabe de una copia de páginas entre dos documentos.
import {
  PDFArray,
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFName,
  PDFRef,
  PDFString,
  type PDFEmbeddedPage,
  type PDFObject,
  type PDFObjectCopier,
  type PDFPage,
} from "@cantoo/pdf-lib";

export const name = (n: string) => PDFName.of(n);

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
  /** Dibujo en que ha quedado el contenido de cada página, si no es ya el de la propia página. */
  drawings?: PDFRef[];
  /** Todo lo copiado del original. */
  copied: () => Iterable<PDFObject>;
}

/** Las páginas de un documento copiadas a otro como dibujos. */
export interface EmbeddedPages extends Pick<PageCopy, "copier" | "target" | "copied"> {
  pages: PDFEmbeddedPage[];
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

export const isText = (value: unknown): value is PDFString | PDFHexString =>
  value instanceof PDFString || value instanceof PDFHexString;

export const textOf = (value: unknown): string => (isText(value) ? value.decodeText() : "");

export const refsOf = (array: PDFArray | undefined): PDFRef[] =>
  array ? array.asArray().filter((item): item is PDFRef => item instanceof PDFRef) : [];

/**
 * Lo que se lee de un documento de origen, una sola vez: al sacar cada página a su PDF se copia miles de veces del mismo. Vale
 * porque el origen no se cambia mientras se copia de él.
 */
export function once<T>(read: (doc: PDFDocument) => T): (doc: PDFDocument) => T {
  const known = new WeakMap<PDFDocument, { value: T }>();
  return (doc) => {
    let entry = known.get(doc);
    if (!entry) known.set(doc, (entry = { value: read(doc) }));
    return entry.value;
  };
}
