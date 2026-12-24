// Los campos de un formulario PDF, sin tocar el PDF: qué son, cómo se escribe un importe y las cuentas que hace el propio
// formulario. Lo usan tanto la biblioteca (fields.ts) como la página, que así no carga pdf-lib para calcular un total.

export type FieldType = "text" | "checkbox" | "radio" | "dropdown" | "optionlist" | "button" | "signature" | "unknown";

export interface FieldRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** Un sitio de la página en el que aparece el campo; en las opciones, con el valor que marca y su etiqueta. */
export interface FieldPlace {
  page: number;
  rect: FieldRect;
  option?: string;
  label?: string;
}

/** Cómo escribe Acrobat un número: decimales, separadores (0 «1,234.56», 1 «1234.56», 2 «1.234,56», 3 «1234,56») y moneda. */
export interface NumberFormat {
  decimals: number;
  style: number;
  parentheses: boolean;
  currency: string;
  before: boolean;
}

/** Cuenta que hace el propio formulario: una operación sobre varios campos o una expresión en notación polaca inversa. */
export type FieldSum =
  | { op: "SUM" | "PRD" | "AVG" | "MIN" | "MAX"; names: string[] }
  | { rpn: (string | number | { field: string })[] };

export type FieldValue = string | boolean | string[];
export type FieldValues = Record<string, FieldValue>;

export interface FormFieldInfo {
  name: string;
  /** Lo que dice el formulario que hay que poner (su descripción o, si no la trae, el nombre sin adornos). */
  label: string;
  type: FieldType;
  value: FieldValue;
  options?: string[];
  multiline?: boolean;
  maxLength?: number;
  /** Una casilla por carácter («peine»). */
  comb?: boolean;
  password?: boolean;
  align?: "left" | "center" | "right";
  /** Tamaño de letra en puntos; 0 es automático. */
  fontSize?: number;
  /** Desplegable en el que se puede escribir otro valor. */
  editable?: boolean;
  required?: boolean;
  readOnly: boolean;
  /** Página (desde 0) del primer sitio, si se conoce. */
  page: number | null;
  /** Posición del primer sitio en la página vista, origen arriba a la izquierda. */
  rect?: FieldRect;
  places: FieldPlace[];
  /** Número de widgets (un campo puede aparecer en varias páginas o sitios). */
  widgets?: number;
  /** Ninguno de sus sitios se ve: el formulario lo tiene escondido. */
  hidden?: boolean;
  /** Patrón de una fecha u hora («dd/mm/yyyy»). */
  pattern?: string;
  number?: NumberFormat;
  sum?: FieldSum;
  /** Campo de firma ya firmado (tiene /V). */
  signed?: boolean;
}

export interface FormInfo {
  xfa: boolean;
  fields: FormFieldInfo[];
  /** Nombres de los campos que se calculan, en el orden en que hay que hacerlo. */
  order?: string[];
  /** El PDF tiene alguna firma digital: cualquier cambio que no sea incremental la invalida. */
  signed?: boolean;
}

/** El número que ha escrito la persona, con coma o con punto: manda el estilo del campo y, si no lo aclara, el último separador. */
export function toNumber(text: string, format?: NumberFormat): number | null {
  let t = text.trim();
  if (format?.currency.trim()) t = t.replace(format.currency.trim(), "");
  t = t.replace(/[\s'’€$£%]/g, "");
  const negative = /^\(.*\)$/.test(t) || t.startsWith("-") || t.endsWith("-");
  t = t.replace(/^[-+(]+|[-)]+$/g, "");
  if (!/^[\d.,]+$/.test(t) || !/\d/.test(t)) return null;
  const comma = format ? format.style === 2 || format.style === 3 : undefined;
  const [dots, commas] = [t.split(".").length - 1, t.split(",").length - 1];
  let decimal = "";
  if (dots && commas) decimal = t.lastIndexOf(".") > t.lastIndexOf(",") ? "." : ",";
  else if (dots + commas === 1) {
    const mark = dots ? "." : ",";
    const groups = /^\d{1,3}[.,]\d{3}$/.test(t);
    const usual = comma === undefined ? mark : comma ? "," : ".";
    decimal = mark === usual || !groups ? mark : "";
  }
  const cleaned = Array.from(t, (ch) => (ch === decimal ? "." : /\d/.test(ch) ? ch : "")).join("");
  const value = Number(cleaned);
  return cleaned && Number.isFinite(value) ? (negative ? -value : value) : null;
}

function grouped(value: number, format: NumberFormat): string {
  const [whole, part] = Math.abs(value).toFixed(format.decimals).split(".");
  const thousands = { 0: ",", 2: ".", 4: "’" }[format.style] ?? "";
  const mark = format.style === 2 || format.style === 3 ? "," : ".";
  const digits = whole.replace(/\B(?=(\d{3})+$)/g, thousands) + (part ? mark + part : "");
  const money = format.before ? format.currency + digits : digits + format.currency;
  if (value >= 0 || !Number(Math.abs(value).toFixed(format.decimals))) return money;
  return format.parentheses ? `(${money})` : `-${money}`;
}

/** Lo que se ve en el campo: un importe con sus separadores y su moneda, como en Acrobat. */
export function shownText(field: Pick<FormFieldInfo, "number">, text: string): string {
  if (!field.number || !text.trim()) return text;
  const value = toNumber(text, field.number);
  return value === null ? text : grouped(value, field.number);
}

/** Lo que se guarda en el campo: el número sin separadores de miles ni moneda. */
export function rawText(field: Pick<FormFieldInfo, "number">, text: string): string {
  if (!field.number || !text.trim()) return text;
  const value = toNumber(text, field.number);
  if (value === null) return text;
  const digits = String(Number(value.toFixed(Math.max(field.number.decimals, 6))));
  return field.number.style === 2 || field.number.style === 3 ? digits.replace(".", ",") : digits;
}

/** Los campos que calcula el propio formulario, con lo que hay escrito ahora. Devuelve solo los que cambian. */
export function computeFields(info: Pick<FormInfo, "fields" | "order">, values: FieldValues): FieldValues {
  const byName = new Map(info.fields.map((f) => [f.name, f]));
  const all: FieldValues = { ...values };
  const changed: FieldValues = {};
  const operands = (name: string): (number | null)[] => {
    const own = byName.get(name);
    const list = own ? [own] : info.fields.filter((f) => f.name.startsWith(`${name}.`));
    return list.map((f) => {
      const value = all[f.name] ?? f.value;
      if (value === true) return toNumber(f.places[0]?.option ?? "") ?? 1;
      return typeof value === "string" ? toNumber(value, f.number) : null;
    });
  };
  for (const name of info.order ?? []) {
    const field = byName.get(name);
    if (!field?.sum) continue;
    let result: number | null = null;
    if ("op" in field.sum) {
      const { op } = field.sum;
      const read = field.sum.names.flatMap(operands);
      const given = read.filter((v): v is number => v !== null);
      // Sin nada escrito, el total se queda vacío (Acrobat pone un cero); a un producto le hacen falta todos.
      if (given.length && (op !== "PRD" || given.length === read.length)) {
        if (op === "PRD") result = given.reduce((a, b) => a * b, 1);
        else if (op === "MIN" || op === "MAX")
          result = given.reduce((a, b) => Math[op === "MIN" ? "min" : "max"](a, b));
        else result = given.reduce((a, b) => a + b, 0) / (op === "AVG" ? read.length : 1);
      }
    } else {
      const stack: number[] = [];
      let some = false;
      for (const item of field.sum.rpn) {
        if (typeof item === "number") stack.push(item);
        else if (typeof item === "object") {
          const read = operands(item.field).filter((v): v is number => v !== null);
          some ||= read.length > 0;
          stack.push(read.reduce((a, b) => a + b, 0));
        } else {
          const b = stack.pop() ?? 0;
          const a = stack.pop() ?? 0;
          stack.push(item === "+" ? a + b : item === "-" ? a - b : item === "*" ? a * b : a / b);
        }
      }
      if (some && Number.isFinite(stack[0])) result = stack[0];
    }
    // 0,1 + 0,2 no puede dar 0,30000000000000004.
    const text =
      result === null ? "" : field.number ? grouped(result, field.number) : String(Number(result.toPrecision(12)));
    const before = all[name] ?? field.value;
    if (before === text) continue;
    // Sin datos de los que partir no se borra lo que ya traía.
    if (result === null && !(name in values)) continue;
    all[name] = text;
    changed[name] = text;
  }
  return changed;
}
