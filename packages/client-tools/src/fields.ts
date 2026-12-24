// Campos de los formularios PDF (AcroForm), para rellenar-pdf, editar-pdf y aplanar-pdf (D-410): leerlos con una etiqueta
// que se entienda y todos sus sitios en la página, rellenarlos como lo haría Acrobat y fijarlos en la hoja.
//
// Aquí nunca se ejecuta el JavaScript del PDF: de las órdenes más comunes (formato de fecha o de número y sumas de otros
// campos) se reconoce el texto y se hace lo mismo; el resto se ignora.
import {
  PDFArray,
  PDFBool,
  PDFButton,
  PDFCheckBox,
  PDFDict,
  PDFDropdown,
  PDFHexString,
  PDFName,
  PDFNumber,
  PDFOptionList,
  PDFRadioGroup,
  PDFRawStream,
  PDFRef,
  PDFSignature,
  PDFStream,
  PDFString,
  PDFTextField,
  concatTransformationMatrix,
  decodePDFRawStream,
  defaultDropdownAppearanceProvider,
  defaultOptionListAppearanceProvider,
  defaultTextFieldAppearanceProvider,
  drawObject,
  popGraphicsState,
  pushGraphicsState,
  type PDFDocument,
  type PDFField,
  type PDFFont,
  type PDFObject,
  type PDFOperator,
  type PDFPage,
  type PDFWidgetAnnotation,
} from "@cantoo/pdf-lib";

import { ToolError } from "./common";
import { canWrite, richAppearance } from "./letras";
import { breaksAnywhere, graphemes, wrapLines } from "./renglones";
import {
  computeFields,
  rawText,
  shownText,
  type FieldPlace,
  type FieldRect,
  type FieldSum,
  type FieldType,
  type FieldValue,
  type FieldValues,
  type FormFieldInfo,
  type FormInfo,
} from "./fieldvalues";

const HIDDEN = 2;
const PRINT = 4;
const NO_VIEW = 32;
const OFF = PDFName.of("Off");
const n = (text: string) => PDFName.of(text);

// ---------------------------------------------------------------- lo que dice el PDF de cada campo

function str(obj: PDFObject | undefined): string {
  return obj instanceof PDFString || obj instanceof PDFHexString ? obj.decodeText() : "";
}

const tidy = (text: string) =>
  text
    .replace(/\s+/g, " ")
    .replace(/^[\s,;/]+|\s+$/g, "")
    .trim();

function clip(text: string, max = 200): string {
  return text.length <= max ? text : `${text.slice(0, max).replace(/\s+\S*$/, "")}…`;
}

function flagsOf(annot: PDFDict): number {
  return (annot.lookupMaybe(n("F"), PDFNumber)?.asNumber() ?? 0) | 0;
}

const visible = (annot: PDFDict) => (flagsOf(annot) & (HIDDEN | NO_VIEW)) === 0;

/** Rectángulo de un widget en la página tal como se ve, con el origen arriba a la izquierda. */
function viewRect(page: PDFPage, r: FieldRect): FieldRect {
  const box = page.getCropBox();
  const turn = ((Math.round(page.getRotation().angle / 90) % 4) + 4) % 4;
  const [W, H] = [box.width, box.height];
  const corners = [
    [r.x - box.x, r.y - box.y],
    [r.x + r.width - box.x, r.y + r.height - box.y],
  ].map(([x, y]) => (turn === 1 ? [y, x] : turn === 2 ? [W - x, y] : turn === 3 ? [H - y, W - x] : [x, H - y]));
  const xs = corners.map((c) => c[0]);
  const ys = corners.map((c) => c[1]);
  return {
    x: Math.min(...xs),
    y: Math.min(...ys),
    width: Math.abs(xs[1] - xs[0]),
    height: Math.abs(ys[1] - ys[0]),
  };
}

function fieldType(field: PDFField): FieldType {
  if (field instanceof PDFTextField) return "text";
  if (field instanceof PDFCheckBox) return "checkbox";
  if (field instanceof PDFRadioGroup) return "radio";
  if (field instanceof PDFDropdown) return "dropdown";
  if (field instanceof PDFOptionList) return "optionlist";
  if (field instanceof PDFButton) return "button";
  if (field instanceof PDFSignature) return "signature";
  return "unknown";
}

/** El script de una acción del campo: «F» da formato, «C» calcula. */
function script(field: PDFField, key: "F" | "C"): string {
  for (const dict of [field.acroField.dict, ...field.acroField.getWidgets().map((w) => w.dict)]) {
    const js = dict.lookupMaybe(n("AA"), PDFDict)?.lookupMaybe(n(key), PDFDict)?.lookup(n("JS"));
    if (js instanceof PDFRawStream) return new TextDecoder("latin1").decode(decodePDFRawStream(js).decode());
    if (js) return str(js);
  }
  return "";
}

const DATES = [
  "m/d",
  "m/d/yy",
  "mm/dd/yy",
  "mm/yy",
  "d-mmm",
  "d-mmm-yy",
  "dd-mmm-yy",
  "yy-mm-dd",
  "mmm-yy",
  "mmmm-yy",
  "mmm d, yyyy",
  "mmmm d, yyyy",
  "m/d/yy h:MM tt",
  "m/d/yy HH:MM",
];
const TIMES = ["HH:MM", "h:MM tt", "HH:MM:ss", "h:MM:ss tt"];
const TEXT = /"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'/g;
/** Los textos entre comillas de un script, con sus caracteres escapados («\u20ac» es €). */
const quoted = (js: string) =>
  [...js.matchAll(TEXT)].map((m) =>
    (m[1] ?? m[2] ?? "")
      .replace(/\\u([0-9a-f]{4})/gi, (_, hex: string) => String.fromCharCode(parseInt(hex, 16)))
      .replace(/\\(.)/g, "$1"),
  );

function formatOf(js: string): Pick<FormFieldInfo, "pattern" | "number"> {
  const date = /AF(Date|Time)_Format(Ex)?\s*\(\s*(?:(\d+)|["'])/.exec(js);
  if (date) return { pattern: date[3] ? (date[1] === "Date" ? DATES : TIMES)[Number(date[3])] : quoted(js)[0] };
  const num = /AFNumber_Format\s*\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*\d+\s*,([\s\S]*?),\s*(true|false)\s*\)/.exec(
    js,
  );
  if (!num) return {};
  return {
    number: {
      decimals: Math.min(10, Number(num[1])),
      style: Number(num[2]),
      parentheses: Number(num[3]) >= 2,
      currency: quoted(num[4])[0] ?? "",
      before: num[5] === "true",
    },
  };
}

/** Las cuentas que se reconocen: AFSimple_Calculate y la «notación simplificada» de Acrobat (BVCALC … EVCALC). */
export function sumOf(js: string): FieldSum | undefined {
  const simple =
    /^\s*AFSimple_Calculate\s*\(\s*["'](SUM|PRD|AVG|MIN|MAX)["']\s*,\s*(new\s+Array\s*\(|\[)?([\s\S]*?)[\])]*\s*\)\s*;?\s*$/.exec(
      js,
    );
  if (simple) {
    const names = quoted(simple[3]).flatMap((t) => (simple[2] ? [t] : t.split(",")));
    const clean = names.map((t) => t.trim()).filter(Boolean);
    return clean.length ? { op: simple[1] as "SUM", names: clean } : undefined;
  }
  const own = /\/\*\*\s*BVCALC\s+([\s\S]*?)\s+EVCALC\s*\*\*\//.exec(js);
  if (!own) return undefined;
  const tokens = own[1].match(/\s+|[-+*/()]|(?:\\.|[^-+*/()\s\\])+/g)?.filter((t) => t.trim()) ?? [];
  if (tokens.length > 2000) return undefined;
  const weight: Record<string, number> = { "+": 1, "-": 1, "*": 2, "/": 2 };
  const out: (string | number | { field: string })[] = [];
  const ops: string[] = [];
  let operand = false; // si lo último ha sido un valor: distingue la resta del signo menos
  for (const token of tokens) {
    if (token === "(") {
      if (operand) return undefined;
      ops.push(token);
    } else if (token === ")") {
      if (!operand) return undefined;
      while (ops.length && ops[ops.length - 1] !== "(") out.push(ops.pop()!);
      if (ops.pop() !== "(") return undefined;
    } else if (weight[token]) {
      if (!operand) {
        if (token !== "-") return undefined;
        out.push(0);
      }
      while (ops.length && (weight[ops[ops.length - 1]] ?? 0) >= weight[token]) out.push(ops.pop()!);
      ops.push(token);
      operand = false;
    } else {
      if (operand) return undefined;
      const text = token.replace(/\\(.)/g, "$1");
      out.push(/^\d+(\.\d+)?$/.test(token) ? Number(token) : { field: text });
      operand = true;
    }
  }
  while (ops.length) out.push(ops.pop()!);
  return operand && !out.includes("(") ? { rpn: out } : undefined;
}

const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" };
const plain = (xml: string) =>
  tidy(
    xml
      .replace(/<[^>]*>/g, " ")
      .replace(/&(?:#x([0-9a-f]+)|#(\d+)|(\w+));/gi, (all, hex?: string, dec?: string, name?: string) =>
        name ? (ENTITIES[name] ?? all) : String.fromCodePoint(Math.min(0x10ffff, parseInt(hex ?? dec!, hex ? 16 : 10))),
      ),
  );

const MAX_XFA = 16 * 1024 * 1024;

/**
 * Las etiquetas que guarda la capa XFA (la que lee el lector de pantalla de Acrobat). Los impresos del IRS y otros muchos
 * no las repiten en el campo, que se llama «topmostSubform[0].Page1[0].f1_01[0]».
 */
export function xfaLabels(doc: PDFDocument): Map<string, string> {
  const labels = new Map<string, string>();
  const xfa = doc.catalog.lookupMaybe(n("AcroForm"), PDFDict)?.lookup(n("XFA"));
  let stream: PDFObject | undefined = xfa;
  if (xfa instanceof PDFArray)
    for (let i = 0; i + 1 < xfa.size(); i += 2) if (str(xfa.lookup(i)) === "template") stream = xfa.lookup(i + 1);
  if (!(stream instanceof PDFRawStream)) return labels;
  const bytes = decodePDFRawStream(stream).decode();
  if (bytes.length > MAX_XFA) return labels;
  const xml = new TextDecoder().decode(bytes);
  const tag = /<(\/?)(?:[\w-]+:)?(subform|area|exclGroup|field|speak|toolTip|caption)\b([^>]*?)(\/?)>/g;
  type Node = { path: string; kind: string; seen: Map<string, number>; best: number };
  const stack: Node[] = [{ path: "", kind: "", seen: new Map(), best: 0 }];
  let open: { kind: string; from: number } | null = null;
  for (let m = tag.exec(xml); m; m = tag.exec(xml)) {
    const [, close, kind, attrs, empty] = m;
    const node = stack[stack.length - 1];
    if (["speak", "toolTip", "caption"].includes(kind)) {
      if (!close && !empty && !open) open = { kind, from: tag.lastIndex };
      else if (close && open?.kind === kind) {
        // Lo que se lee en voz alta manda sobre el globo de ayuda, y este sobre el rótulo.
        const rank = kind === "speak" ? 3 : kind === "toolTip" ? 2 : 1;
        const text = plain(xml.slice(open.from, m.index));
        if (text && rank > node.best && (node.kind === "field" || node.kind === "exclGroup")) {
          node.best = rank;
          labels.set(node.path, clip(text));
        }
        open = null;
      }
    } else if (close) {
      if (stack.length > 1) stack.pop();
    } else {
      const name = /\bname="([^"]*)"/.exec(attrs)?.[1] || `#${kind}`;
      const index = node.seen.get(name) ?? 0;
      node.seen.set(name, index + 1);
      const path = `${node.path ? `${node.path}.` : ""}${name}[${index}]`;
      if (!empty) stack.push({ path, kind, seen: new Map(), best: 0 });
    }
  }
  return labels;
}

/** El nombre del campo sin los adornos de los programas que los crean: «topmostSubform[0].Page1[0].Fecha_alta[0]» es «Fecha alta». */
function readable(name: string): string {
  const last = /\[\d+\]/.test(name) ? (name.split(".").pop() ?? name).replace(/\[\d+\]/g, "") : name;
  return tidy(last.replace(/_+/g, " ")) || name;
}

/** El estado «marcado» de un widget de casilla u opción. */
function onState(widget: PDFWidgetAnnotation): PDFName | undefined {
  try {
    return widget.getOnValue();
  } catch {
    return undefined;
  }
}

interface Choice {
  state: PDFName;
  key: string;
}

/** Los valores que puede tomar una casilla o un grupo de opciones, uno por estado distinto. */
function choicesOf(field: PDFCheckBox | PDFRadioGroup): Choice[] {
  const exports = field.acroField.getExportValues()?.map((v) => v.decodeText());
  const found: Choice[] = [];
  field.acroField.getWidgets().forEach((widget, i) => {
    const state = onState(widget);
    if (state && !found.some((c) => c.state === state)) found.push({ state, key: exports?.[i] ?? state.decodeText() });
  });
  // Dos opciones con el mismo texto no se distinguirían: entonces manda el nombre interno.
  const unique = new Set(found.map((c) => c.key)).size === found.length;
  return unique ? found : found.map((c) => ({ state: c.state, key: c.state.decodeText() }));
}

function chosen(field: PDFCheckBox | PDFRadioGroup): PDFName {
  const value = field.acroField.dict.lookup(n("V"));
  if (value instanceof PDFName) return value;
  const states = field.acroField.getWidgets().map((w) => w.dict.lookup(n("AS")));
  return (states.find((s) => s instanceof PDFName && s !== OFF) as PDFName | undefined) ?? OFF;
}

/** Texto que se ve y valor que se guarda de cada opción de una lista. */
function listOf(field: PDFDropdown | PDFOptionList): { shown: string; saved: string }[] {
  return field.acroField.getOptions().map(({ value, display }) => ({
    shown: (display ?? value).decodeText(),
    saved: value.decodeText(),
  }));
}

function listValues(field: PDFDropdown | PDFOptionList): string[] {
  const list = listOf(field);
  return field.acroField.getValues().map((v) => {
    const text = v.decodeText();
    return (list.find((o) => o.saved === text) ?? list.find((o) => o.shown === text))?.shown ?? text;
  });
}

function savedText(field: PDFTextField): string {
  try {
    return field.getText() ?? "";
  } catch {
    // Texto con formato: sin valor normal, se queda su texto sin el formato.
    return plain(str(field.acroField.dict.lookup(n("RV"))));
  }
}

function daSize(da: string | undefined): number | undefined {
  const size = /(-?[\d.]+)\s+Tf\b/.exec(da ?? "")?.[1];
  return size === undefined ? undefined : Math.max(0, Number(size) || 0);
}

const isReadOnly = (field: PDFField, sum: FieldSum | undefined, js: string) =>
  // Un total que solo sabe calcular el JavaScript del PDF se deja escribir a mano: si no, se quedaría vacío para siempre.
  field.isReadOnly() && !(field instanceof PDFTextField && !sum && js.trim());

export function readFields(doc: PDFDocument): FormInfo {
  const form = doc.getForm();
  const xfa = form.hasXFA();
  let labels = new Map<string, string>();
  try {
    if (xfa) labels = xfaLabels(doc);
  } catch {
    // Una capa XFA rota no impide rellenar los campos.
  }
  const pages = doc.getPages();
  const at = new Map<PDFDict, [number, number]>(); // página y puesto de cada widget en ella
  pages.forEach((page, p) => {
    const annots = page.node.Annots();
    for (let i = 0; annots && i < annots.size(); i += 1) {
      const annot = annots.lookup(i);
      if (annot instanceof PDFDict) at.set(annot, [p, i]);
    }
  });
  const place = new Map<FormFieldInfo, [number, number]>();
  const fields = form.getFields().map((field) => {
    const type = fieldType(field);
    const name = field.getName();
    const widgets = field.acroField.getWidgets();
    const calc = script(field, "C");
    const sum = field instanceof PDFTextField ? sumOf(calc) : undefined;
    const info: FormFieldInfo = {
      name,
      label: "",
      type,
      value: "",
      readOnly: isReadOnly(field, sum, calc),
      page: null,
      places: [],
      widgets: widgets.length,
      sum,
    };
    if (field.isRequired()) info.required = true;
    let choices: Choice[] = [];
    if (field instanceof PDFTextField) {
      Object.assign(info, formatOf(script(field, "F")));
      info.value = shownText(info, savedText(field));
      info.multiline = field.isMultiline();
      info.maxLength = field.getMaxLength();
      info.comb = field.isCombed() && Boolean(info.maxLength);
      info.password = field.isPassword();
      info.align = (["left", "center", "right"] as const)[field.getAlignment()] ?? "left";
      info.fontSize = daSize(widgets[0]?.getDefaultAppearance()) ?? daSize(field.acroField.getDefaultAppearance()) ?? 0;
    } else if (field instanceof PDFCheckBox || field instanceof PDFRadioGroup) {
      choices = choicesOf(field);
      const now = chosen(field);
      // Casillas que comparten nombre y marcan cosas distintas («Sí» y «No»): se elige una, como en un grupo de opciones.
      if (field instanceof PDFRadioGroup || choices.length > 1) {
        info.type = "radio";
        info.options = choices.map((c) => c.key);
        info.value = choices.find((c) => c.state === now)?.key ?? "";
      } else {
        info.value = now !== OFF && (!choices.length || choices[0].state === now);
      }
    } else if (field instanceof PDFDropdown || field instanceof PDFOptionList) {
      info.options = listOf(field).map((o) => o.shown);
      const selected = listValues(field);
      info.value = field instanceof PDFDropdown ? (selected[0] ?? "") : selected;
      if (field instanceof PDFDropdown) info.editable = field.isEditable();
    } else if (field instanceof PDFSignature) {
      info.signed = field.acroField.dict.has(n("V"));
    }
    const own = tidy(str(field.acroField.dict.lookup(n("TU"))) || str(widgets[0]?.dict.lookup(n("TU"))));
    info.label = clip(own || labels.get(name) || readable(name));
    let first: [number, number] | undefined;
    for (const widget of widgets) {
      const spot = at.get(widget.dict);
      if (!spot || !visible(widget.dict)) continue;
      first ??= spot;
      const item: FieldPlace = { page: spot[0], rect: viewRect(pages[spot[0]], widget.getRectangle()) };
      const state = info.type === "radio" ? onState(widget) : undefined;
      if (state) {
        item.option = choices.find((c) => c.state === state)?.key;
        const label = tidy(str(widget.dict.lookup(n("TU"))));
        if (label && label !== info.label) item.label = clip(label);
      }
      info.places.push(item);
    }
    if (widgets.length && !info.places.length) info.hidden = true;
    const known = first ?? widgets.map((w) => at.get(w.dict)).find(Boolean);
    if (known) {
      place.set(info, known);
      info.page = known[0];
      info.rect = info.places[0]?.rect ?? viewRect(pages[known[0]], widgets[0].getRectangle());
    }
    return info;
  });
  // En el orden de la página: el del tabulador, que es el de las anotaciones salvo que pida ir por filas.
  const rows = pages.map((p) => p.node.lookup(n("Tabs")) === n("R"));
  fields.sort((a, b) => {
    const [pa, ia] = place.get(a) ?? [1e9, 0];
    const [pb, ib] = place.get(b) ?? [1e9, 0];
    if (pa !== pb) return pa - pb;
    if (rows[pa] && a.rect && b.rect && Math.abs(a.rect.y - b.rect.y) > 4) return a.rect.y - b.rect.y;
    return rows[pa] && a.rect && b.rect ? a.rect.x - b.rect.x : ia - ib;
  });
  const info: FormInfo = { xfa, fields, signed: fields.some((f) => f.signed) };
  const sums = new Set(fields.filter((f) => f.sum).map((f) => f.name));
  if (sums.size) {
    const order = form.acroForm.dict.lookupMaybe(n("CO"), PDFArray);
    const byDict = new Map(form.getFields().map((f) => [f.acroField.dict, f.getName()]));
    const listed: string[] = [];
    for (let i = 0; order && i < order.size(); i += 1) {
      const dict = order.lookup(i);
      const name = dict instanceof PDFDict ? byDict.get(dict) : undefined;
      if (name && sums.delete(name)) listed.push(name);
    }
    info.order = [...listed, ...sums];
  }
  return info;
}

// ---------------------------------------------------------------- escribir los valores

/** Si el dibujo de una casilla no sirve: no lo hay, no dice cuánto mide (mPDF) o escribe la marca con una letra que no trae. */
function unusable(widget: PDFWidgetAnnotation): boolean {
  const normal = widget.dict.lookupMaybe(n("AP"), PDFDict)?.lookup(n("N"));
  const state = onState(widget);
  const stream = normal instanceof PDFDict && state ? normal.lookup(state) : undefined;
  if (!(stream instanceof PDFStream) || !stream.dict.has(n("BBox"))) return true;
  if (!(stream instanceof PDFRawStream) || stream.dict.lookupMaybe(n("Resources"), PDFDict)?.has(n("Font")))
    return false;
  return /\bTf\b/.test(new TextDecoder("latin1").decode(decodePDFRawStream(stream).decode()));
}

/** Pone una casilla o una opción en `state`, con el dibujo que trae el propio formulario o, si no sirve, uno nuevo. */
function mark(field: PDFCheckBox | PDFRadioGroup, state: PDFName): void {
  const widgets = field.acroField.getWidgets();
  if (widgets.some(unusable)) field.updateAppearances();
  field.acroField.dict.set(n("V"), state);
  for (const widget of widgets) widget.setAppearanceState(onState(widget) === state ? state : OFF);
}

const covers = (font: PDFFont, text: string) => {
  const known = new Set(font.getCharacterSet());
  return Array.from(text).every((ch) => /\s/.test(ch) || known.has(ch.codePointAt(0)!));
};

const MULTILINE_MAX = 12;

/**
 * Tamaño de letra automático donde la biblioteca se pasa: en un cuadro de varias líneas llenaba el hueco (una palabra, a 80
 * puntos) y en un «peine» se salía por arriba. Como Acrobat: 12 puntos o los que quepan, y tres cuartos del alto.
 */
function autoSize(field: PDFTextField, text: string, font: PDFFont, width: number, height: number): number | undefined {
  if (field.isMultiline()) {
    const [w, h] = [Math.max(1, width - 4), Math.max(1, height - 4)];
    // Las palabras se miden una vez, a un punto: componer el texto en cada tamaño tardaba segundos con uno largo.
    const space = font.widthOfTextAtSize(" ", 1);
    const lines = text.split(/\r\n?|\n/).map((line) => line.split(" ").map((word) => font.widthOfTextAtSize(word, 1)));
    const lineHeight = font.heightAtSize(1) * 1.2;
    const unspaced = breaksAnywhere(text);
    for (let size = MULTILINE_MAX; size > 4; size -= 0.5) {
      if (unspaced) {
        const rows = wrapLines(text, (part) => font.widthOfTextAtSize(part, size), w).length;
        if (rows * lineHeight * size <= h) return size;
        continue;
      }
      let count = 0;
      for (const words of lines) {
        count += 1;
        let used = 0;
        for (const [i, word] of words.entries()) {
          if (i && (used + space + word) * size > w) {
            count += 1;
            used = word;
          } else used += (i ? space : 0) + word;
        }
      }
      if (count * lineHeight * size <= h) return size;
    }
    return 4;
  }
  if (!field.isCombed()) return undefined;
  const cell = width / Math.max(1, field.getMaxLength() ?? 1);
  const widest = Math.max(0.1, ...graphemes(text).map((ch) => font.widthOfTextAtSize(ch, 1)));
  return Math.max(4, Math.floor(Math.min(height * 0.75, (cell * 0.95) / widest) * 10) / 10);
}

/** Pinta en el dibujo de cada campo las letras que la fuente no tiene (D-412) y le añade las imágenes que usa. */
function missingLetters(doc: PDFDocument, font: PDFFont) {
  const used: { widget: PDFWidgetAnnotation; resources: ReturnType<typeof richAppearance>["resources"] }[] = [];
  return {
    of(widget: PDFWidgetAnnotation, ops: PDFOperator[] | { normal: PDFOperator[] }): PDFOperator[] {
      const drawn = richAppearance(doc, font, Array.isArray(ops) ? ops : ops.normal);
      if (drawn.resources.length) used.push({ widget, resources: drawn.resources });
      return drawn.ops;
    },
    finish() {
      for (const { widget, resources } of used) {
        const stream = appearanceOf(widget.dict);
        const dict = (stream instanceof PDFRef ? doc.context.lookup(stream, PDFStream) : stream)?.dict;
        const own = dict?.lookupMaybe(n("Resources"), PDFDict);
        for (const { kind, name, ref } of resources) {
          const group = own?.lookupMaybe(n(kind), PDFDict) ?? doc.context.obj({});
          group.set(name, ref);
          own?.set(n(kind), group);
        }
      }
    },
  };
}

/** Vuelve a dibujar los campos recién creados cuyo texto no cabe en la fuente (hacer-pdf-rellenable). */
export function drawMissing(doc: PDFDocument, font: PDFFont): void {
  if (!canWrite(font)) return;
  for (const field of doc.getForm().getFields()) {
    const text =
      field instanceof PDFTextField
        ? (field.getText() ?? "")
        : field instanceof PDFOptionList
          ? field.getOptions().join("")
          : field instanceof PDFDropdown
            ? field.getSelected().join("")
            : "";
    if (text && !covers(font, text)) draw(doc, field as PDFTextField | PDFDropdown | PDFOptionList, font);
  }
}

/**
 * Dibuja el valor de un campo de texto o de lista. La biblioteca cambia además la letra declarada en el campo (/DA) por la
 * suya, que el formulario no conoce, y congela el tamaño automático: se deja como estaba, para que quien siga editando el
 * formulario en su programa escriba con la letra de siempre.
 */
function draw(doc: PDFDocument, field: PDFTextField | PDFDropdown | PDFOptionList, font: PDFFont): void {
  const letters = missingLetters(doc, font);
  const holders = [field.acroField, ...field.acroField.getWidgets()];
  const saved = holders.map((h) => h.dict.get(n("DA")));
  const restore = () =>
    holders.forEach((h, i) => {
      const da = saved[i];
      if (da) h.dict.set(n("DA"), da);
      else h.dict.delete(n("DA"));
    });
  if (field instanceof PDFTextField)
    field.updateAppearances(font, (f, widget, face) => {
      restore(); // el tamaño calculado para un sitio no vale para el siguiente
      const text = f.getText() ?? "";
      const size = daSize(widget.getDefaultAppearance()) ?? daSize(f.acroField.getDefaultAppearance());
      const { width, height } = widget.getRectangle();
      const best = size ? undefined : autoSize(f, text, face, width, height);
      if (best) {
        const da = widget.getDefaultAppearance() ?? f.acroField.getDefaultAppearance() ?? "/Helv 0 Tf 0 g";
        const fixed = /Tf\b/.test(da) ? da.replace(/-?[\d.]+(\s+Tf\b)/, `${best}$1`) : `/Helv ${best} Tf ${da}`;
        widget.setDefaultAppearance(fixed);
      }
      if (!f.isMultiline() || !breaksAnywhere(text))
        return letters.of(widget, defaultTextFieldAppearanceProvider(f, widget, face));
      // La biblioteca solo cambia de renglón en los espacios, y el chino y el japonés no los llevan.
      const letter = size || best || MULTILINE_MAX;
      f.setText(wrapLines(text, (part) => face.widthOfTextAtSize(part, letter), Math.max(1, width - 4)).join("\n"));
      const drawn = defaultTextFieldAppearanceProvider(f, widget, face);
      f.setText(text);
      return letters.of(widget, drawn);
    });
  else if (field instanceof PDFDropdown)
    field.updateAppearances(font, (f, widget, face) => {
      restore();
      return letters.of(widget, defaultDropdownAppearanceProvider(f, widget, face));
    });
  else
    field.updateAppearances(font, (f, widget, face) => {
      restore();
      return letters.of(widget, defaultOptionListAppearanceProvider(f, widget, face));
    });
  letters.finish();
  restore();
}

const same = (a: FieldValue, b: FieldValue) => JSON.stringify(a) === JSON.stringify(b);

/**
 * Escribe los valores en sus campos. Solo toca los que cambian: lo que ya venía relleno conserva su aspecto. Devuelve los
 * nombres que no existen. `fixed`: el formulario se va a aplanar, así que cada valor tiene que quedar dibujado.
 */
export function fillFields(doc: PDFDocument, values: FieldValues, font: PDFFont, fixed = false): string[] {
  const form = doc.getForm();
  const info = readFields(doc);
  const known = new Map(info.fields.map((f) => [f.name, f]));
  const byName = new Map<string, PDFField[]>();
  for (const field of form.getFields()) byName.set(field.getName(), [...(byName.get(field.getName()) ?? []), field]);
  const wanted = { ...values, ...computeFields(info, values) };
  const unknown: string[] = [];
  for (const [name, value] of Object.entries(wanted)) {
    const before = known.get(name);
    if (!before || !byName.has(name)) {
      unknown.push(name);
      continue;
    }
    if ((before.readOnly && !before.sum) || same(before.value, value)) continue;
    for (const field of byName.get(name)!) write(doc, field, before, value, font, fixed);
  }
  return unknown;
}

function write(
  doc: PDFDocument,
  field: PDFField,
  info: FormFieldInfo,
  value: FieldValue,
  font: PDFFont,
  fixed: boolean,
) {
  const form = doc.getForm();
  if (field instanceof PDFCheckBox || field instanceof PDFRadioGroup) {
    const choices = choicesOf(field);
    if (info.type === "radio") {
      const choice = choices.find((c) => c.key === value);
      if (choice || !value) mark(field, choice?.state ?? OFF);
    } else {
      const on = value === true || value === "true" || value === "on";
      mark(field, on ? (choices[0]?.state ?? n("Yes")) : OFF); // sin dibujo propio, la biblioteca llama «Yes» a la marca
    }
    return;
  }
  let raw: PDFObject | undefined;
  let shown = "";
  if (field instanceof PDFTextField) {
    let text = Array.isArray(value) ? value.join(", ") : typeof value === "boolean" ? (value ? "X" : "") : value;
    const max = field.getMaxLength();
    if (max !== undefined) text = text.slice(0, max);
    const stored = rawText(info, text);
    shown = field.isPassword() ? "*".repeat(text.length) : shownText(info, text);
    field.disableRichFormatting();
    for (const key of ["RV", "DS"]) field.acroField.dict.delete(n(key));
    // El dibujo puede ser más largo que el valor (puntos de los miles, moneda) y pasarse del máximo del campo.
    if (max !== undefined && shown.length > max) field.removeMaxLength();
    field.setText(shown || undefined);
    if (stored !== shown) raw = PDFHexString.fromText(stored);
    if (max !== undefined) field.acroField.setMaxLength(max);
  } else if (field instanceof PDFDropdown || field instanceof PDFOptionList) {
    const list = listOf(field);
    const given = (Array.isArray(value) ? value : [String(value)]).filter(Boolean);
    const free = field instanceof PDFDropdown && field.isEditable();
    const picked = free ? given : given.filter((v) => list.some((o) => o.shown === v));
    field.clear();
    field.acroField.dict.delete(n("I"));
    if (picked.length) {
      if (field instanceof PDFDropdown) field.select(picked[0]);
      else field.select(field.isMultiselect() ? picked : picked[0]);
      // La biblioteca guarda el texto que se ve; lo que espera quien recibe el formulario es su valor interno.
      const inner = (field instanceof PDFDropdown ? picked.slice(0, 1) : picked).map(
        (v) => list.find((o) => o.shown === v)?.saved ?? v,
      );
      if (inner.some((v, i) => v !== picked[i])) {
        const saved = inner.map((v) => PDFHexString.fromText(v));
        raw = saved.length === 1 ? saved[0] : doc.context.obj(saved);
      }
      shown = picked.join("");
    }
  } else return;
  if (covers(font, shown) || canWrite(font)) draw(doc, field, font);
  else if (fixed) throw new ToolError("INVALID_OPTIONS", "font_chars");
  else {
    // Escrituras que la letra incluida no tiene y sin quien las pinte: las dibuja el lector con las suyas.
    for (const widget of field.acroField.getWidgets()) widget.dict.delete(n("AP"));
    form.acroForm.dict.set(n("NeedAppearances"), PDFBool.True);
    form.markFieldAsClean(field.ref);
  }
  if (raw) field.acroField.dict.set(n("V"), raw);
}

// ---------------------------------------------------------------- fijar en la página y limpiar

function numbers(arr: PDFArray | undefined, fallback: number[]): number[] {
  if (!arr) return fallback;
  return fallback.map((v, i) => {
    const item = i < arr.size() ? arr.lookup(i) : undefined;
    return item instanceof PDFNumber ? item.asNumber() : v;
  });
}

/** Dibujo normal de una anotación en su estado actual (`AS`), si tiene. */
export function appearanceOf(annot: PDFDict): PDFRef | PDFStream | null {
  const ap = annot.lookupMaybe(n("AP"), PDFDict);
  if (!ap) return null;
  const normal = ap.get(n("N"));
  const resolved = ap.lookup(n("N"));
  if (resolved instanceof PDFStream) return normal instanceof PDFRef ? normal : resolved;
  if (resolved instanceof PDFDict) {
    const state = annot.lookup(n("AS"));
    const key = state instanceof PDFName ? state : OFF;
    const item = resolved.get(key);
    const stream = resolved.lookup(key);
    if (stream instanceof PDFStream) return item instanceof PDFRef ? item : stream;
  }
  return null;
}

/** Dibuja en la página el aspecto de una anotación, con su caja, su giro y su escala (algoritmo 8.1 de la norma). */
export function stampAppearance(doc: PDFDocument, page: PDFPage, annot: PDFDict, key: string): boolean {
  const ap = appearanceOf(annot);
  if (!ap || !visible(annot)) return false;
  const stream = (ap instanceof PDFRef ? doc.context.lookup(ap) : ap) as PDFStream;
  const [rx0, ry0, rx1, ry1] = numbers(annot.lookupMaybe(n("Rect"), PDFArray), [0, 0, 0, 0]);
  if (!stream.dict.has(n("BBox")))
    stream.dict.set(n("BBox"), doc.context.obj([0, 0, Math.abs(rx1 - rx0), Math.abs(ry1 - ry0)]));
  stream.dict.set(n("Subtype"), n("Form"));
  const [bx0, by0, bx1, by1] = numbers(stream.dict.lookupMaybe(n("BBox"), PDFArray), [0, 0, 1, 1]);
  const [a, b, c, d, e, f] = numbers(stream.dict.lookupMaybe(n("Matrix"), PDFArray), [1, 0, 0, 1, 0, 0]);
  const corners = [
    [bx0, by0],
    [bx1, by0],
    [bx0, by1],
    [bx1, by1],
  ].map(([x, y]) => [a * x + c * y + e, b * x + d * y + f]);
  const tx0 = Math.min(...corners.map((p) => p[0]));
  const ty0 = Math.min(...corners.map((p) => p[1]));
  const tx1 = Math.max(...corners.map((p) => p[0]));
  const ty1 = Math.max(...corners.map((p) => p[1]));
  const sx = tx1 > tx0 ? Math.abs(rx1 - rx0) / (tx1 - tx0) : 1;
  const sy = ty1 > ty0 ? Math.abs(ry1 - ry0) / (ty1 - ty0) : 1;
  const ref = ap instanceof PDFRef ? ap : doc.context.register(ap);
  const name = page.node.newXObject(key, ref);
  page.pushOperators(
    pushGraphicsState(),
    concatTransformationMatrix(sx, 0, 0, sy, Math.min(rx0, rx1) - tx0 * sx, Math.min(ry0, ry1) - ty0 * sy),
    drawObject(name),
    popGraphicsState(),
  );
  return true;
}

/** Un botón que no se imprime (restablecer, enviar) no pinta nada en un documento ya fijado. */
function deadButton(annot: PDFDict): boolean {
  const inherited = (key: string): PDFObject | undefined => {
    let dict: PDFDict | undefined = annot;
    for (let depth = 0; dict && depth < 32; depth += 1) {
      const value = dict.lookup(n(key));
      if (value) return value;
      dict = dict.lookupMaybe(n("Parent"), PDFDict);
    }
    return undefined;
  };
  const flags = inherited("Ff");
  const push = inherited("FT") === n("Btn") && flags instanceof PDFNumber && (flags.asNumber() & (1 << 16)) !== 0;
  return push && (flagsOf(annot) & PRINT) === 0;
}

/** Los campos pasan a ser contenido de la página. Lo que el formulario tiene escondido no sale. Devuelve cuántos había. */
export function flattenFields(doc: PDFDocument, font?: PDFFont): number {
  const acro = doc.catalog.lookupMaybe(n("AcroForm"), PDFDict);
  if (acro) {
    const form = doc.getForm();
    const stale = acro.lookup(n("NeedAppearances")) === PDFBool.True; // el dibujo guardado puede no ser el del valor
    for (const field of form.getFields()) {
      const widgets = field.acroField.getWidgets();
      if ((field instanceof PDFCheckBox || field instanceof PDFRadioGroup) && widgets.some(unusable))
        mark(field, chosen(field));
      if (!(field instanceof PDFTextField || field instanceof PDFDropdown || field instanceof PDFOptionList)) continue;
      if (!stale && widgets.every((w) => appearanceOf(w.dict))) continue;
      try {
        const text = field instanceof PDFTextField ? savedText(field) : listValues(field).join("");
        const face = font ?? form.getDefaultFont();
        if (text && (covers(face, text) || canWrite(face))) draw(doc, field, face);
      } catch {
        // Un campo que no se puede dibujar se queda como lo trae el archivo.
      }
    }
  }
  let count = 0;
  for (const page of doc.getPages()) {
    const annots = page.node.Annots();
    if (!annots) continue;
    const keep: PDFObject[] = [];
    for (let i = 0; i < annots.size(); i += 1) {
      const annot = annots.lookup(i);
      if (!(annot instanceof PDFDict) || annot.lookup(n("Subtype")) !== n("Widget")) {
        keep.push(annots.get(i));
        continue;
      }
      if (!deadButton(annot)) stampAppearance(doc, page, annot, "Campo");
      count += 1;
    }
    if (count) page.node.set(n("Annots"), doc.context.obj(keep));
  }
  if (acro) doc.catalog.delete(n("AcroForm"));
  return count;
}
