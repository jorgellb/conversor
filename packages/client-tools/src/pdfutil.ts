// Utilidades de bajo nivel sobre @cantoo/pdf-lib: fuentes, marcadores, cajas y contenido de página.
import fontkit from "@cantoo/fontkit";
import {
  PDFArray,
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFName,
  PDFNull,
  PDFRawStream,
  PDFRef,
  StandardFonts,
  decodePDFRawStream,
  type PDFFont,
  type PDFPage,
} from "@cantoo/pdf-lib";

import { destOf, destinations, writeOutline, type OutlineNode } from "./documento";
import { enrichFont, type LetterPainter } from "./letras";
import { dictAt, textOf } from "./objetos";

export type FontKind = "sans" | "serif" | "mono";
export type FontStyle = "regular" | "bold" | "italic" | "bolditalic";
/** Devuelve los bytes TTF de Noto Sans, Serif o Sans Mono (A.0). En el navegador se cargan de /fonts. */
export type FontLoader = ((kind: FontKind, style?: FontStyle) => Promise<Uint8Array | null>) & {
  /** Pinta con las letras del equipo lo que esas fuentes no tienen (D-412). */
  painter?: LetterPainter;
};

const STANDARD: Record<FontKind, Record<FontStyle, StandardFonts>> = {
  sans: {
    regular: StandardFonts.Helvetica,
    bold: StandardFonts.HelveticaBold,
    italic: StandardFonts.HelveticaOblique,
    bolditalic: StandardFonts.HelveticaBoldOblique,
  },
  serif: {
    regular: StandardFonts.TimesRoman,
    bold: StandardFonts.TimesRomanBold,
    italic: StandardFonts.TimesRomanItalic,
    bolditalic: StandardFonts.TimesRomanBoldItalic,
  },
  mono: {
    regular: StandardFonts.Courier,
    bold: StandardFonts.CourierBold,
    italic: StandardFonts.CourierOblique,
    bolditalic: StandardFonts.CourierBoldOblique,
  },
};

export async function embedFont(
  doc: PDFDocument,
  kind: FontKind,
  loader?: FontLoader,
  style: FontStyle = "regular",
): Promise<PDFFont> {
  const bytes = loader ? await loader(kind, style) : null;
  if (bytes) {
    doc.registerFontkit(fontkit);
    const font = await doc.embedFont(bytes, { subset: true });
    await enrichFont(font, { kind, style }, bytes, loader!);
    return font;
  }
  return doc.embedFont(STANDARD[kind][style]);
}

/** Con fuentes estándar (solo en pruebas) los caracteres fuera de WinAnsi se sustituyen por «?». */
export function encodable(font: PDFFont, text: string): string {
  try {
    font.encodeText(text);
    return text;
  } catch {
    return Array.from(text)
      .map((ch) => {
        try {
          font.encodeText(ch);
          return ch;
        } catch {
          return "?";
        }
      })
      .join("");
  }
}

export interface OutlineItem {
  title: string;
  pageIndex: number;
}

/** Crea marcadores de primer nivel que apuntan a páginas del documento, con los que lleve cada uno dentro. */
export function addOutline(doc: PDFDocument, items: (OutlineItem & { children?: OutlineNode[] })[]): void {
  const pages = doc.getPages();
  writeOutline(
    doc,
    items.map((item) => {
      const dest = PDFArray.withContext(doc.context);
      [pages[item.pageIndex].ref, PDFName.of("XYZ"), PDFNull, PDFNull, PDFNull].forEach((part) => dest.push(part));
      return { title: PDFHexString.fromText(item.title), dest, children: item.children ?? [], open: true, look: [] };
    }),
  );
}

/** Marcadores de primer nivel con su página de destino (para dividir por marcadores). */
export function readTopLevelOutline(doc: PDFDocument): OutlineItem[] {
  const resolve = destinations(doc);
  const pageIndex = new Map(doc.getPages().map((page, i) => [page.ref, i]));
  const items: OutlineItem[] = [];
  const seen = new Set<PDFDict>();
  let node = dictAt(dictAt(doc.catalog, "Outlines"), "First");
  while (node && !seen.has(node)) {
    seen.add(node);
    const target = destOf(node, resolve)?.asArray()[0];
    const index = target instanceof PDFRef ? pageIndex.get(target) : undefined;
    if (index !== undefined) items.push({ title: textOf(node.lookup(PDFName.of("Title"))), pageIndex: index });
    node = dictAt(node, "Next");
  }
  return items;
}

/** Caja visible de la página (CropBox o MediaBox). */
export function visibleBox(page: PDFPage): { x: number; y: number; width: number; height: number } {
  return page.getCropBox();
}

/** Bytes de contenido de la página ya descomprimidos (para detectar páginas en blanco y en pruebas). */
export function pageContent(page: PDFPage): Uint8Array {
  const contents = page.node.Contents();
  const streams: PDFRawStream[] = [];
  if (contents instanceof PDFArray) {
    for (let i = 0; i < contents.size(); i += 1) {
      const s = contents.lookup(i);
      if (s instanceof PDFRawStream) streams.push(s);
    }
  } else if (contents instanceof PDFRawStream) {
    streams.push(contents);
  }
  const parts = streams.map((s) => decodePDFRawStream(s).decode());
  const total = parts.reduce((n, p) => n + p.length + 1, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const p of parts) {
    out.set(p, offset);
    offset += p.length;
    out[offset] = 10;
    offset += 1;
  }
  return out;
}

const PAINT = /(^|\s)(Tj|TJ|'|"|Do|f\*?|F|B\*?|b\*?|S|s|sh|BI)(?=\s|$)/;

/** Una página es «en blanco» si su contenido no pinta nada (sin texto, imágenes ni trazados). */
export function isBlankPage(page: PDFPage): boolean {
  const text = new TextDecoder("latin1").decode(pageContent(page));
  return !PAINT.test(text);
}
