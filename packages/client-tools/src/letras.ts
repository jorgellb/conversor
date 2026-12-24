// Letras que las Noto de la web no tienen (D-412): emojis, «✓», «→», chino, árabe, hindi… En el PDF salían como cuadraditos
// vacíos, aunque en la pantalla se vieran bien. Aquí, cada tramo que la fuente no cubre lo pinta el navegador con las letras del
// equipo, y va en el PDF como imagen con su texto invisible encima (se busca y se copia); el resto sigue siendo texto normal.
import fontkit from "@cantoo/fontkit";
import {
  PDFHexString,
  PDFName,
  PDFOperator,
  PDFOperatorNames,
  PDFString,
  TextRenderingMode,
  beginText,
  concatTransformationMatrix,
  drawObject,
  endText,
  popGraphicsState,
  pushGraphicsState,
  setCharacterSqueeze,
  setFillingRgbColor,
  setFontAndSize,
  setGraphicsState,
  setTextMatrix,
  setTextRenderingMode,
  showText,
  type Color,
  type PDFDocument,
  type PDFFont,
  type PDFPage,
  type PDFRef,
  type Rotation,
} from "@cantoo/pdf-lib";
import { zlibSync } from "fflate";

import type { FontKind, FontLoader, FontStyle } from "./pdfutil";
import { RTL, graphemes, rightToLeft } from "./renglones";

export interface LetterFace {
  kind: FontKind;
  style: FontStyle;
}

export interface PaintedLetters {
  /** RGBA sin premultiplicar, recortado a la tinta. */
  data: Uint8ClampedArray | Uint8Array;
  width: number;
  height: number;
  /** Del origen del texto al borde izquierdo y del renglón (la línea base) al borde de arriba, en píxeles. */
  left: number;
  top: number;
}

/** Quien pinta con las letras del equipo: un lienzo en el worker (apps/web/src/workers/letter-painter.ts). */
export interface LetterPainter {
  /** Da de alta la Noto, para que lo que mezcla escrituras (un número en una frase árabe) case con el resto. */
  load(face: LetterFace, bytes: Uint8Array): Promise<void>;
  /** Avance del texto, en emes. */
  measure(text: string, face: LetterFace): number;
  /** El texto a `px` píxeles por eme; `outline`, en emes. `null` si no deja tinta. */
  paint(
    text: string,
    face: LetterFace,
    px: number,
    color: string,
    outline?: { color: string; width: number },
  ): PaintedLetters | null;
}

type Coverage = { hasGlyphForCodePoint(cp: number): boolean };
type Matrix = [number, number, number, number, number, number];
type Rgb = [number, number, number];

export interface Run {
  text: string;
  /** Lo pinta el navegador: la fuente no lo tiene. */
  painted: boolean;
}

/** Si la fuente tiene esa letra. Un emoji compuesto o con su selector se pinta entero, aunque tenga alguna de sus partes. */
function covered(font: Coverage, letter: string): boolean {
  if (/\u200D|\uFE0F|\u20E3/.test(letter)) return false;
  return Array.from(letter).every((ch) => {
    const cp = ch.codePointAt(0)!;
    return (
      cp <= 0x20 || (cp >= 0x7f && cp <= 0xa0) || /\p{Cf}|\p{Zl}|\p{Zp}/u.test(ch) || font.hasGlyphForCodePoint(cp)
    );
  });
}

/** Tramos del texto según quién los escribe; `null` si la fuente lo tiene todo. */
export function splitRuns(font: Coverage, text: string): Run[] | null {
  if (!/[^\u0000-\u00FF]/.test(text) && Array.from(text).every((ch) => covered(font, ch))) return null;
  const letters = graphemes(text);
  const missing = letters.map((l) => !covered(font, l));
  if (!missing.includes(true)) return null;
  // De derecha a izquierda, el orden de los tramos depende de toda la frase: la compone entera el navegador.
  if (RTL.test(text)) return [{ text, painted: true }];
  const runs: Run[] = [];
  letters.forEach((letter, i) => {
    const between = letter === " " && missing[i - 1] && missing[i + 1];
    const painted = missing[i] || between;
    const last = runs.at(-1);
    if (last && last.painted === painted && (!painted || last.text.length < 200)) last.text += letter;
    else runs.push({ text: letter, painted });
  });
  return runs;
}

interface Rich {
  face: LetterFace;
  painter: LetterPainter;
  runs(text: string): Run[] | null;
  width(text: string, size: number): number;
  encode(text: string): PDFHexString;
}

const rich = new WeakMap<PDFFont, Rich>();
/** De qué texto sale cada cadena ya codificada, para rehacer los dibujos de los campos de formulario. */
const sources = new WeakMap<PDFHexString, string>();

/** Enseña a la fuente a medir y escribir lo que no tiene. Sin quien pinte (pruebas, navegador antiguo), queda como estaba. */
export async function enrichFont(
  font: PDFFont,
  face: LetterFace,
  bytes: Uint8Array,
  loader: FontLoader,
): Promise<void> {
  const painter = loader.painter;
  const coverage = (font as unknown as { embedder?: { font?: Coverage } }).embedder?.font;
  if (!painter || !coverage?.hasGlyphForCodePoint) return;
  await painter.load(face, bytes);
  const known = new Map<string, Run[] | null>();
  const width = font.widthOfTextAtSize.bind(font);
  const encode = font.encodeText.bind(font);
  const entry: Rich = {
    face,
    painter,
    width,
    encode,
    runs(text) {
      let runs = known.get(text);
      if (runs === undefined) {
        if (known.size > 5000) known.clear();
        runs = splitRuns(coverage, text);
        known.set(text, runs);
      }
      return runs;
    },
  };
  rich.set(font, entry);
  font.widthOfTextAtSize = (text, size) =>
    entry.runs(text)?.reduce((sum, run) => sum + runWidth(entry, run, size), 0) ?? width(text, size);
  font.encodeText = (text) => {
    const out = encode(text);
    if (entry.runs(text)) sources.set(out, text);
    return out;
  };
}

const runWidth = (r: Rich, run: Run, size: number) =>
  run.painted ? r.painter.measure(run.text, r.face) * size : r.width(run.text, size);

/** Si la fuente puede escribir el texto entero, con sus letras o pintando las que le faltan. */
export const canWrite = (font: PDFFont) => rich.has(font);

// ---------------------------------------------------------------- la imagen y su texto

const hexOf = (c: Rgb) =>
  `#${c
    .map((v) =>
      Math.round(Math.max(0, Math.min(1, v)) * 255)
        .toString(16)
        .padStart(2, "0"),
    )
    .join("")}`;

interface PlacedImage {
  ref: PDFRef;
  /** Caja en emes desde el origen del texto, con la Y hacia arriba. */
  box: [x: number, y: number, w: number, h: number];
}

interface Hidden {
  font: PDFRef;
  map: PDFRef;
  /** Letras de más de una unidad de UTF-16 y su código. */
  clusters: Map<string, number>;
}

interface DocLetters {
  images: Map<string, PlacedImage | null>;
  hidden?: Hidden;
}
const perDoc = new WeakMap<PDFDocument, DocLetters>();
const lettersOf = (doc: PDFDocument) => {
  let entry = perDoc.get(doc);
  if (!entry) perDoc.set(doc, (entry = { images: new Map() }));
  return entry;
};

/** Píxeles por eme que caben en un lienzo de 12 megapíxeles y 8.000 de ancho: el iPhone deja en blanco los de más de 16,7. */
function maxPx(painter: LetterPainter, text: string, face: LetterFace): number {
  const wide = painter.measure(text, face) + 1;
  return Math.min(8000 / wide, Math.sqrt(12e6 / (wide * 3.4)));
}

/** Color y opacidad por separado. Lo transparente lleva el color de al lado: al reducir la imagen no sale un cerco oscuro. */
function split(ink: PaintedLetters, color: Rgb): { rgb: Uint8Array; alpha: Uint8Array } {
  const { data, width, height } = ink;
  const rgb = new Uint8Array(width * height * 3);
  const alpha = new Uint8Array(width * height);
  const plain = color.map((v) => Math.round(v * 255));
  for (let y = 0; y < height; y += 1) {
    let near = plain;
    for (let i = y * width; i < (y + 1) * width; i += 1) {
      alpha[i] = data[i * 4 + 3];
      if (alpha[i]) near = [data[i * 4], data[i * 4 + 1], data[i * 4 + 2]];
      rgb.set(near, i * 3);
    }
  }
  return { rgb, alpha };
}

function image(
  doc: PDFDocument,
  r: Rich,
  text: string,
  points: number,
  color: Rgb,
  outline?: { color: Rgb; width: number },
): PlacedImage | null {
  // 400 puntos por pulgada al tamaño impreso.
  const px = Math.round(Math.max(24, Math.min((points * 400) / 72, maxPx(r.painter, text, r.face))));
  const stroke = outline && { color: hexOf(outline.color), width: outline.width };
  const key = JSON.stringify([r.face.kind, r.face.style, px, hexOf(color), stroke, text]);
  const { images } = lettersOf(doc);
  const known = images.get(key);
  if (known !== undefined) return known;
  const ink = r.painter.paint(text, r.face, px, hexOf(color), stroke);
  let placed: PlacedImage | null = null;
  if (ink) {
    const { rgb, alpha } = split(ink, color);
    const common = { Type: "XObject", Subtype: "Image", Width: ink.width, Height: ink.height, BitsPerComponent: 8 };
    const mask = doc.context.register(doc.context.flateStream(alpha, { ...common, ColorSpace: "DeviceGray" }));
    const ref = doc.context.register(doc.context.flateStream(rgb, { ...common, ColorSpace: "DeviceRGB", SMask: mask }));
    placed = { ref, box: [ink.left / px, (ink.top - ink.height) / px, ink.width / px, ink.height / px] };
  }
  images.set(key, placed);
  return placed;
}

const hex4 = (unit: number) => unit.toString(16).toUpperCase().padStart(4, "0");
const utf16 = (text: string) => Array.from({ length: text.length }, (_, i) => hex4(text.charCodeAt(i))).join("");
/** Zona de uso privado de Unicode: U+E000 a U+F8FF. */
const PRIVATE = 0xe000;
const PRIVATE_SIZE = 0x1900;

/** Una TrueType propia (fontTools) con una sola letra vacía de medio eme: el texto que lleva se busca y se copia, y no se ve. */
const INVISIBLE =
  "AAEAAAAKAIAAAwAgT1MvMkWWQ+IAAAEoAAAAYGNtYXAADABzAAABkAAAADRnbHlmAAAAAAAAAcwAAAABaGVhZGELQ2oAAACsAAAANmhoZWEDhf8IAAAA5AAAACRobXR4AfQAAAAAAYgAAAAGbG9jYQAAAAAAAAHEAAAABm1heHAAAwACAAABCAAAACBuYW1lA4sPjQAAAdAAAABKcG9zdAADAAAAAAIcAAAAIAABAAAAAQAARidwpl8PPPUAAwPoAAAAAAAAAAAAAAAAAAAAAAAA/wYB9AOEAAAAAwACAAAAAAAAAAEAAAOE/wYAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAEAAAACAAAAAAAAAAAAAgAAAAAAAAAAAAAAAAAAAAAAAwH0AZAABQAEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAAPz8/PwAAACAAIAOE/wYAAAOEAPoAAAAAAAAAAAAAAAAAAAAgAAAB9AAAAAAAAAAAAAIAAAADAAAAFAADAAEAAAAUAAQAIAAAAAQABAABAAAAIP//AAAAIP///+EAAQAAAAAAAAAAAAAAAAAAAAAAAAADACoAAwABBAkAAQASAAAAAwABBAkAAgAOABIAAwABBAkABgASAAAASQBuAHYAaQBzAGkAYgBsAGUAUgBlAGcAdQBsAGEAcgAAAAMAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=";
const INVISIBLE_WIDTH = 0.5;

/** Qué dice cada código: el suyo propio en Unicode, salvo los de la zona privada, que se dan a las letras de varias piezas. */
function hiddenMap(clusters: Map<string, number>): string {
  const rows = [...clusters].map(([letter, code]) => `<${hex4(code)}> <${utf16(letter)}>`);
  const blocks: string[] = [];
  for (let i = 0; i < rows.length; i += 100) {
    const part = rows.slice(i, i + 100);
    blocks.push(`${part.length} beginbfchar\n${part.join("\n")}\nendbfchar\n`);
  }
  return `/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /Adobe-Identity-UCS def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
2 beginbfrange
<0000> <D7FF> <0000>
<F900> <FFFF> <F900>
endbfrange
${blocks.join("")}endcmap
CMapName currentdict /CMap defineresource pop
end
end`;
}

/** Código de una letra: un emoji ocupa dos unidades de UTF-16, y suelto en dos códigos hay lectores que lo copian roto. */
function hiddenCode(doc: PDFDocument, hidden: Hidden, letter: string): string {
  const unit = letter.charCodeAt(0);
  if (letter.length === 1 && (unit < 0xd800 || unit >= 0xf900)) return hex4(unit);
  let code = hidden.clusters.get(letter);
  if (code === undefined) {
    if (hidden.clusters.size >= PRIVATE_SIZE) return hex4(0xfffd);
    code = PRIVATE + hidden.clusters.size;
    hidden.clusters.set(letter, code);
    doc.context.assign(hidden.map, doc.context.flateStream(hiddenMap(hidden.clusters)));
  }
  return hex4(code);
}

/** La fuente invisible del documento, como en los PDF con OCR: el código de una letra es su propio Unicode. */
function hiddenFont(doc: PDFDocument): Hidden {
  const entry = lettersOf(doc);
  if (entry.hidden) return entry.hidden;
  const { context } = doc;
  const file = Uint8Array.from(atob(INVISIBLE), (c) => c.charCodeAt(0));
  const FontName = "AAAAAA+Invisible";
  const descriptor = context.obj({
    Type: "FontDescriptor",
    FontName,
    Flags: 4,
    FontBBox: [0, -250, 500, 900],
    ItalicAngle: 0,
    Ascent: 900,
    Descent: -250,
    CapHeight: 900,
    StemV: 80,
    FontFile2: context.register(context.flateStream(file, { Length1: file.length })),
  });
  // Todas las letras llevan al mismo dibujo vacío.
  const glyphs = new Uint8Array(2 * 65_536);
  for (let i = 1; i < glyphs.length; i += 2) glyphs[i] = 1;
  const cid = context.obj({
    Type: "Font",
    Subtype: "CIDFontType2",
    BaseFont: FontName,
    CIDSystemInfo: { Registry: PDFString.of("Adobe"), Ordering: PDFString.of("Identity"), Supplement: 0 },
    FontDescriptor: context.register(descriptor),
    DW: INVISIBLE_WIDTH * 1000,
    CIDToGIDMap: context.register(context.flateStream(glyphs)),
  });
  const map = context.register(context.flateStream(hiddenMap(new Map())));
  const font = context.register(
    context.obj({
      Type: "Font",
      Subtype: "Type0",
      BaseFont: FontName,
      Encoding: "Identity-H",
      DescendantFonts: [context.register(cid)],
      ToUnicode: map,
    }),
  );
  entry.hidden = { font, map, clusters: new Map() };
  return entry.hidden;
}

/**
 * Las letras en el orden en que se ven, de izquierda a derecha, que es como las espera un lector de PDF: él vuelve a dar la vuelta
 * a lo que está en hebreo o en árabe. Versión corta del algoritmo de Unicode, de sobra para un renglón.
 */
function visualOrder(text: string): string[] {
  const letters = graphemes(text);
  if (!RTL.test(text)) return letters;
  const sides = letters.map((l) => (RTL.test(l) ? "R" : /[\p{L}\p{N}]/u.test(l) ? "L" : ""));
  const base = rightToLeft(text) ? "R" : "L";
  const spans: { side: string; letters: string[] }[] = [];
  letters.forEach((letter, i) => {
    let side = sides[i];
    if (!side) {
      const [before, after] = [sides.slice(0, i).findLast(Boolean), sides.slice(i + 1).find(Boolean)];
      side = before && before === after ? before : base;
    }
    if (spans.at(-1)?.side === side) spans.at(-1)!.letters.push(letter);
    else spans.push({ side, letters: [letter] });
  });
  if (base === "R") spans.reverse();
  return spans.flatMap((s) => (s.side === "R" ? s.letters.reverse() : s.letters));
}

/** Las letras, estiradas a lo que ocupan en la imagen. De derecha a izquierda van juntas: sueltas, PDFium baraja las palabras. */
function hiddenText(doc: PDFDocument, hidden: Hidden, r: Rich, text: string): PDFOperator[] {
  const letters = visualOrder(text);
  const own = letters.map((l) => r.painter.measure(l, r.face));
  const total = r.painter.measure(text, r.face);
  const k = total / (own.reduce((a, b) => a + b, 0) || 1);
  const widths = RTL.test(text) ? letters.map(() => total / letters.length) : own.map((w) => w * k);
  const groups: { width: number; codes: string }[] = [];
  letters.forEach((letter, i) => {
    const code = hiddenCode(doc, hidden, letter);
    const last = groups.at(-1);
    if (last && Math.abs(last.width - widths[i]) < 0.01) last.codes += code;
    else groups.push({ width: widths[i], codes: code });
  });
  return groups.flatMap(({ width, codes }) => [
    setCharacterSqueeze(Math.round((10_000 * width) / INVISIBLE_WIDTH) / 100),
    showText(PDFHexString.of(codes)),
  ]);
}

/** Da nombre a un recurso en la página o en el dibujo de un campo. */
export type UseResource = (kind: "XObject" | "Font", ref: PDFRef) => PDFName;

export interface RichPlace {
  tm: Matrix;
  size: number;
  color: Rgb;
  /** Nombre de la fuente normal donde se escribe. */
  fontName: PDFName;
  use: UseResource;
  /** Puntos de la página por unidad de `size` (1 si no hay escala). */
  scale?: number;
  outline?: { color: Rgb; width: number; ops: PDFOperator[] };
}

const moved = ([a, b, c, d, e, f]: Matrix, dx: number, dy: number): Matrix => [
  a,
  b,
  c,
  d,
  e + a * dx + c * dy,
  f + b * dx + d * dy,
];

/** Los tramos de un renglón, cada uno con su técnica, o `null` si la fuente lo tiene todo y se escribe como siempre. */
export function richText(doc: PDFDocument, font: PDFFont, text: string, o: RichPlace): PDFOperator[] | null {
  const r = rich.get(font);
  const runs = r?.runs(text);
  if (!r || !runs) return null;
  const points = o.size * (o.scale ?? 1);
  const ops: PDFOperator[] = [];
  const write = (at: Matrix, run: Run, before: PDFOperator[]) =>
    ops.push(
      pushGraphicsState(),
      ...before,
      beginText(),
      setFontAndSize(o.fontName, o.size),
      setTextMatrix(...at),
      showText(r.encode(run.text)),
      endText(),
      popGraphicsState(),
    );
  let dx = 0;
  const placed = runs.map((run) => {
    const at = moved(o.tm, dx, 0);
    dx += runWidth(r, run, o.size);
    return { run, at };
  });
  // El contorno de todo va debajo del relleno de todo.
  if (o.outline)
    for (const { run, at } of placed)
      if (!run.painted) write(at, run, [...o.outline.ops, setTextRenderingMode(TextRenderingMode.Outline)]);
  for (const { run, at } of placed) {
    if (!run.painted) {
      write(at, run, [setFillingRgbColor(...o.color)]);
      continue;
    }
    const outline = o.outline && { color: o.outline.color, width: o.outline.width / o.size };
    const drawn = image(doc, r, run.text, points, o.color, outline);
    if (drawn) {
      const [x, y, w, h] = drawn.box.map((v) => v * o.size);
      const [a, b, c, d, e, f] = moved(at, x, y);
      ops.push(
        pushGraphicsState(),
        concatTransformationMatrix(a * w, b * w, c * h, d * h, e, f),
        drawObject(o.use("XObject", drawn.ref)),
        popGraphicsState(),
      );
    }
    const hidden = hiddenFont(doc);
    ops.push(
      pushGraphicsState(),
      beginText(),
      setTextRenderingMode(TextRenderingMode.Invisible),
      setFontAndSize(o.use("Font", hidden.font), o.size),
      setTextMatrix(...at),
      ...hiddenText(doc, hidden, r, run.text),
      endText(),
      popGraphicsState(),
    );
  }
  return ops;
}

// ---------------------------------------------------------------- en una página

const names = new WeakMap<object, Map<string, PDFName>>();

/** Nombre de un recurso en la página, sin repetirlo aunque se use mil veces (una marca de agua en mosaico). */
function named(page: PDFPage, key: string, create: () => PDFName): PDFName {
  let known = names.get(page.node);
  if (!known) names.set(page.node, (known = new Map()));
  let name = known.get(key);
  if (!name) known.set(key, (name = create()));
  return name;
}

export const pageResources =
  (page: PDFPage): UseResource =>
  (kind, ref) =>
    named(page, `${kind} ${ref.tag}`, () =>
      kind === "XObject" ? page.node.newXObject("Letras", ref) : page.node.newFontDictionary("Letras", ref),
    );

export interface WriteOptions {
  x: number;
  y: number;
  size: number;
  font: PDFFont;
  color?: Color;
  opacity?: number;
  rotate?: Rotation;
}

/** `page.drawText` de un renglón que además escribe lo que la fuente no tiene. */
export function writeText(page: PDFPage, text: string, o: WriteOptions): void {
  const angle = ((o.rotate?.angle ?? 0) * (o.rotate?.type === "radians" ? 180 / Math.PI : 1) * Math.PI) / 180;
  const [cos, sin] = [Math.cos(angle), Math.sin(angle)];
  const c = o.color as { red?: number; green?: number; blue?: number } | undefined;
  const ops = richText(page.doc, o.font, text, {
    tm: [cos, sin, -sin, cos, o.x, o.y],
    size: o.size,
    color: [c?.red ?? 0, c?.green ?? 0, c?.blue ?? 0],
    fontName: named(page, `font ${o.font.ref.tag}`, () => page.node.newFontDictionary(o.font.name, o.font.ref)),
    use: pageResources(page),
  });
  if (!ops) {
    page.drawText(text, o);
    return;
  }
  const opacity = o.opacity ?? 1;
  const faded =
    opacity < 1
      ? [
          setGraphicsState(
            named(page, `gs ${opacity}`, () =>
              page.node.newExtGState("GS", page.doc.context.obj({ Type: "ExtGState", ca: opacity, CA: opacity })),
            ),
          ),
        ]
      : [];
  page.pushOperators(pushGraphicsState(), ...faded, ...ops, popGraphicsState());
}

// ---------------------------------------------------------------- en el dibujo de un campo de formulario

const numbersOf = (op: PDFOperator) =>
  ((op as unknown as { args?: { asNumber?(): number }[] }).args ?? []).map((a) => a.asNumber?.() ?? 0);
const opName = (op: PDFOperator) => (op as unknown as { name: string }).name;

/**
 * Rehace los operadores con los que la biblioteca dibuja un campo: cada renglón con letras que faltan sale por tramos. Devuelve
 * también los recursos que hay que añadir al dibujo.
 */
export function richAppearance(
  doc: PDFDocument,
  font: PDFFont,
  ops: PDFOperator[],
): { ops: PDFOperator[]; resources: { kind: "XObject" | "Font"; name: PDFName; ref: PDFRef }[] } {
  const resources: { kind: "XObject" | "Font"; name: PDFName; ref: PDFRef }[] = [];
  const use: UseResource = (kind, ref) => {
    const found = resources.find((r) => r.ref === ref);
    if (found) return found.name;
    const name = PDFName.of(`Letras${resources.length + 1}`);
    resources.push({ kind, name, ref });
    return name;
  };
  const out: PDFOperator[] = [];
  let tm: Matrix = [1, 0, 0, 1, 0, 0];
  let size = 0;
  let fontName = PDFName.of("Helv");
  let color: Rgb = [0, 0, 0];
  for (const op of ops) {
    const args = (op as unknown as { args?: unknown[] }).args ?? [];
    const v = numbersOf(op);
    switch (opName(op)) {
      case PDFOperatorNames.SetFontAndSize:
        fontName = args[0] as PDFName;
        size = v[1];
        break;
      case PDFOperatorNames.SetTextMatrix:
        tm = v as Matrix;
        break;
      case PDFOperatorNames.NonStrokingColorGray:
        color = [v[0], v[0], v[0]];
        break;
      case PDFOperatorNames.NonStrokingColorRgb:
        color = v as Rgb;
        break;
      case PDFOperatorNames.NonStrokingColorCmyk:
        color = [0, 1, 2].map((i) => (1 - v[i]) * (1 - v[3])) as Rgb;
        break;
      case PDFOperatorNames.ShowText: {
        const text = sources.get(args[0] as PDFHexString);
        const parts = text === undefined ? null : richText(doc, font, text, { tm, size, color, fontName, use });
        if (parts) {
          // Una imagen no puede ir dentro de un bloque de texto: se cierra y se vuelve a abrir.
          out.push(endText(), ...parts, beginText());
          continue;
        }
      }
    }
    out.push(op);
  }
  return { ops: out, resources };
}

// ---------------------------------------------------------------- en una imagen (collage y tarjetas, que pinta resvg)

const CRC = Array.from({ length: 256 }, (_, i) => {
  let c = i;
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function pngOf(ink: PaintedLetters): Uint8Array {
  const row = ink.width * 4;
  const raw = new Uint8Array((row + 1) * ink.height);
  for (let y = 0; y < ink.height; y += 1) raw.set(ink.data.subarray(y * row, (y + 1) * row), y * (row + 1) + 1);
  const chunk = (type: string, data: Uint8Array) => {
    const out = new Uint8Array(data.length + 12);
    const view = new DataView(out.buffer);
    view.setUint32(0, data.length);
    out.set(new TextEncoder().encode(type), 4);
    out.set(data, 8);
    let crc = 0xffffffff;
    for (let i = 4; i < data.length + 8; i += 1) crc = CRC[(crc ^ out[i]) & 255] ^ (crc >>> 8);
    view.setUint32(data.length + 8, (crc ^ 0xffffffff) >>> 0);
    return out;
  };
  const head = new Uint8Array(13);
  const view = new DataView(head.buffer);
  view.setUint32(0, ink.width);
  view.setUint32(4, ink.height);
  head.set([8, 6, 0, 0, 0], 8);
  const parts = [
    new Uint8Array([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10]),
    chunk("IHDR", head),
    chunk("IDAT", zlibSync(raw, { level: 3 })),
    chunk("IEND", new Uint8Array()),
  ];
  const png = new Uint8Array(parts.reduce((sum, p) => sum + p.length, 0));
  parts.reduce((at, p) => (png.set(p, at), at + p.length), 0);
  return png;
}

const unescapeXml = (s: string) =>
  s
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&");

/**
 * Sustituye por una imagen los `<text>` que la Noto no puede escribir, en su sitio y con su sombra y su giro. `pxPerUnit`:
 * píxeles de la imagen final por unidad del SVG; `add` guarda el PNG y devuelve su referencia.
 */
export async function paintMissingText(
  svg: string,
  loader: FontLoader | undefined,
  pxPerUnit: number,
  add: (png: Uint8Array) => string,
): Promise<string> {
  const painter = loader?.painter;
  if (!painter) return svg;
  const fonts = new Map<string, Coverage | null>();
  const faceOf = (attrs: string): LetterFace => {
    const bold = /font-weight="bold"/.test(attrs);
    const italic = /font-style="italic"/.test(attrs);
    return {
      kind: /font-family="[^"]*Mono/i.test(attrs) ? "mono" : /font-family="[^"]*Serif/i.test(attrs) ? "serif" : "sans",
      style: bold && italic ? "bolditalic" : bold ? "bold" : italic ? "italic" : "regular",
    };
  };
  const texts = [...svg.matchAll(/<text ([^>]*)>([^<]*)<\/text>/g)];
  for (const [, attrs, content] of texts) {
    const face = faceOf(attrs);
    const key = `${face.kind}-${face.style}`;
    if (fonts.has(key) || !/[^\u0000-\u00FF]/.test(content)) continue;
    const bytes = await loader(face.kind, face.style);
    fonts.set(key, bytes && (fontkit.create(bytes) as unknown as Coverage));
    if (bytes) await painter.load(face, bytes);
  }
  const n = (v: number) => (Math.round(v * 1000) / 1000).toString();
  return svg.replace(/<text ([^>]*)>([^<]*)<\/text>/g, (tag, attrs: string, content: string) => {
    const face = faceOf(attrs);
    const coverage = fonts.get(`${face.kind}-${face.style}`);
    const text = unescapeXml(content);
    if (!coverage || !splitRuns(coverage, text)) return tag;
    const attr = (name: string) => new RegExp(`(?:^|\\s)${name}="([^"]*)"`).exec(attrs)?.[1];
    const size = Number(attr("font-size"));
    const px = Math.max(8, Math.min(size * pxPerUnit, maxPx(painter, text, face)));
    const stroke = attr("stroke");
    const ink = painter.paint(
      text,
      face,
      px,
      attr("fill") ?? "#000000",
      stroke ? { color: stroke, width: Number(attr("stroke-width")) / size } : undefined,
    );
    if (!ink) return "";
    const unit = size / px;
    const advance = painter.measure(text, face) * size;
    const anchor = attr("text-anchor");
    const x =
      Number(attr("x")) - (anchor === "middle" ? advance / 2 : anchor === "end" ? advance : 0) + ink.left * unit;
    const kept = ["filter", "transform", "opacity"].map((k) => (attr(k) ? ` ${k}="${attr(k)}"` : "")).join("");
    return `<image x="${n(x)}" y="${n(Number(attr("y")) - ink.top * unit)}" width="${n(ink.width * unit)}" height="${n(ink.height * unit)}" preserveAspectRatio="none" href="${add(pngOf(ink))}"${kept}/>`;
  });
}
