// D-410: rellenar formularios reales. Cada prueba reproduce, en pequeño, un fallo visto en un impreso oficial.
import {
  PDFDict,
  PDFDocument,
  PDFHexString,
  PDFName,
  PDFNumber,
  PDFRawStream,
  PDFString,
  StandardFonts,
  decodePDFRawStream,
  type PDFField,
  type PDFObject,
} from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { applyEdits, inspectForm } from "../src/edit";
import { computeFields, shownText, toNumber, type NumberFormat } from "../src/fieldvalues";
import { sumOf } from "../src/fields";
import { runClientTool } from "../src/index";

const n = (text: string) => PDFName.of(text);
const load = (bytes: Uint8Array) => PDFDocument.load(bytes, { updateMetadata: false });
// Sin que la biblioteca redibuje los campos ni quite la capa XFA al guardar.
const infile = async (doc: PDFDocument) => ({
  name: "impreso.pdf",
  bytes: await doc.save({ updateFieldAppearances: false }),
});

/** Todo el texto dibujado en el archivo, lo use alguna página o no (en hexadecimal de WinAnsi). */
async function everything(bytes: Uint8Array): Promise<string> {
  const doc = await load(bytes);
  let out = "";
  for (const [, obj] of doc.context.enumerateIndirectObjects())
    if (obj instanceof PDFRawStream) {
      try {
        out += new TextDecoder("latin1").decode(decodePDFRawStream(obj).decode());
      } catch {
        // imágenes y otros flujos
      }
    } else out += obj.toString();
  return out;
}

const hex = (text: string) => Array.from(text, (c) => c.charCodeAt(0).toString(16).toUpperCase()).join("");
const da = (field: PDFField) =>
  [field.acroField.getDefaultAppearance(), ...field.acroField.getWidgets().map((w) => w.getDefaultAppearance())].find(
    Boolean,
  );
const look = (field: PDFField, i = 0) => {
  const stream = field.acroField.getWidgets()[i].getAppearances()!.normal;
  const real = stream instanceof PDFRawStream ? stream : field.doc.context.lookup(stream as PDFObject);
  return new TextDecoder("latin1").decode(
    real instanceof PDFRawStream
      ? decodePDFRawStream(real).decode()
      : (real as unknown as { getContents(): Uint8Array }).getContents(),
  );
};
const sizeOf = (field: PDFField, i = 0) => Number(/([\d.]+) Tf/.exec(look(field, i))![1]);

function action(doc: PDFDocument, field: PDFField, key: string, js: string) {
  const own = field.acroField.dict.lookupMaybe(n("AA"), PDFDict) ?? doc.context.obj({});
  own.set(n(key), doc.context.obj({ S: "JavaScript", JS: PDFString.of(js.replace(/\\/g, "\\\\")) }));
  field.acroField.dict.set(n("AA"), own);
}

describe("lo que se lee de cada campo", () => {
  it("la etiqueta es la descripción, la de la capa XFA o el nombre sin adornos", async () => {
    const doc = await PDFDocument.create();
    const page = doc.addPage();
    const form = doc.getForm();
    for (const [i, name] of ["raiz.P1.f1_01", "raiz.P1.f1_02", "raiz.P1.Fecha_alta"].entries())
      form.createTextField(name).addToPage(page, { x: 20, y: 700 - 40 * i, width: 100, height: 20 });
    form.getTextField("raiz.P1.f1_02").acroField.dict.set(n("TU"), PDFHexString.fromText(" NIF del\ncónyuge "));
    // Nombres como los que crea Adobe LiveCycle: «raiz[0].P1[0].f1_01[0]».
    const rename = (dict: PDFDict) => {
      dict.set(n("T"), PDFString.of(`${(dict.lookup(n("T")) as PDFString).decodeText()}[0]`));
      const kids = dict.lookup(n("Kids")) as unknown as { asArray(): PDFObject[] } | undefined;
      for (const kid of kids?.asArray() ?? []) {
        const child = doc.context.lookup(kid);
        if (child instanceof PDFDict && child.has(n("T"))) rename(child);
      }
    };
    const top = form.acroForm.dict.lookup(n("Fields")) as unknown as { asArray(): PDFObject[] };
    for (const ref of top.asArray()) rename(doc.context.lookup(ref, PDFDict));
    const xml = `<template><subform name="raiz"><subform name="P1"><field name="f1_01"><caption><value><text>1</text></value></caption>
      <assist><speak>1. Nombre &amp; apellidos. </speak></assist></field></subform></subform></template>`;
    form.acroForm.dict.set(
      n("XFA"),
      doc.context.obj([PDFString.of("template"), doc.context.register(doc.context.flateStream(xml))]),
    );
    const bytes = await doc.save({ updateFieldAppearances: false });
    const info = await inspectForm({ name: "x.pdf", bytes });
    expect(info.fields.map((f) => f.label)).toEqual(["1. Nombre & apellidos.", "NIF del cónyuge", "Fecha alta"]);
    expect(info.fields[0].name).toBe("raiz[0].P1[0].f1_01[0]");
  });

  it("un campo en dos páginas tiene sus dos sitios, y lo escondido no se enseña", async () => {
    const doc = await PDFDocument.create();
    const [a, b] = [doc.addPage([400, 400]), doc.addPage([400, 400])];
    const field = doc.getForm().createTextField("expediente");
    field.addToPage(a, { x: 10, y: 370, width: 100, height: 20, borderWidth: 0 });
    field.addToPage(b, { x: 50, y: 10, width: 100, height: 20, borderWidth: 0 });
    const secret = doc.getForm().createTextField("interno");
    secret.addToPage(a, { x: 10, y: 10, width: 100, height: 20 });
    secret.acroField.getWidgets()[0].dict.set(n("F"), PDFNumber.of(2));
    const { fields } = await inspectForm(await infile(doc));
    const first = fields.find((f) => f.name === "expediente")!;
    expect(first.places.map((p) => [p.page, Math.round(p.rect.x), Math.round(p.rect.y)])).toEqual([
      [0, 10, 10],
      [1, 50, 370],
    ]);
    expect(fields.find((f) => f.name === "interno")).toMatchObject({ hidden: true, places: [] });
  });

  it("un XFA puro, que solo trae la página «Please wait…», se rechaza diciendo por qué", async () => {
    const doc = await PDFDocument.create();
    doc.addPage();
    doc.catalog.set(n("NeedsRendering"), doc.context.obj(true));
    doc.getForm().acroForm.dict.set(n("XFA"), doc.context.register(doc.context.flateStream("<template/>")));
    await expect(inspectForm(await infile(doc))).rejects.toMatchObject({
      code: "UNSUPPORTED_FORMAT",
      message: "xfa_dynamic:impreso.pdf",
    });
  });
});

describe("lo que se escribe", () => {
  it("el campo conserva su letra y su tamaño automático, y cada sitio se dibuja con el que le toca", async () => {
    const doc = await PDFDocument.create();
    const page = doc.addPage();
    const field = doc.getForm().createTextField("nombre");
    field.addToPage(page, { x: 20, y: 700, width: 200, height: 40 });
    field.addToPage(page, { x: 20, y: 600, width: 200, height: 12 });
    for (const w of field.acroField.getWidgets()) w.dict.delete(n("DA"));
    field.acroField.setDefaultAppearance("/Helv 0 Tf 0 0 1 rg");
    const { bytes } = await applyEdits(await infile(doc), { fields: { nombre: "Ana" } });
    const out = (await load(bytes)).getForm().getTextField("nombre");
    expect(da(out)).toBe("/Helv 0 Tf 0 0 1 rg");
    expect(sizeOf(out, 0)).toBeGreaterThan(sizeOf(out, 1) * 2);
  });

  it("en un cuadro grande de varias líneas la letra automática no pasa de 12 puntos y baja si hace falta", async () => {
    const doc = await PDFDocument.create();
    const page = doc.addPage();
    for (const [i, name] of ["corto", "largo"].entries()) {
      const field = doc.getForm().createTextField(name);
      field.enableMultiline();
      field.addToPage(page, { x: 20, y: 500 - 200 * i, width: 300, height: 150 });
      field.acroField.setDefaultAppearance("/Helv 0 Tf 0 g");
      field.acroField.getWidgets()[0].dict.delete(n("DA"));
    }
    const { bytes } = await applyEdits(await infile(doc), {
      fields: { corto: "Ninguna", largo: "Una observación muy larga. ".repeat(60) },
    });
    const form = (await load(bytes)).getForm();
    expect(sizeOf(form.getTextField("corto"))).toBe(12);
    expect(sizeOf(form.getTextField("largo"))).toBeLessThan(10);
  });

  it("una lista guarda su valor interno, no el texto que se ve", async () => {
    const doc = await PDFDocument.create();
    const field = doc.getForm().createDropdown("provincia");
    field.addToPage(doc.addPage(), { x: 20, y: 700, width: 200, height: 20 });
    field.acroField.setOptions([
      { value: PDFHexString.fromText("28"), display: PDFHexString.fromText("Madrid") },
      { value: PDFHexString.fromText("29"), display: PDFHexString.fromText("Málaga") },
    ]);
    field.acroField.dict.set(n("V"), PDFHexString.fromText("28"));
    const file = await infile(doc);
    const { fields } = await inspectForm(file);
    expect(fields[0]).toMatchObject({ value: "Madrid", options: ["Madrid", "Málaga"] });
    const { bytes } = await applyEdits(file, { fields: { provincia: "Málaga" } });
    const out = (await load(bytes)).getForm().getDropdown("provincia");
    expect((out.acroField.dict.lookup(n("V")) as PDFHexString).decodeText()).toBe("29");
    expect((await inspectForm({ name: "b.pdf", bytes })).fields[0].value).toBe("Málaga");
  });

  it("de varias casillas con el mismo nombre se puede marcar cualquiera (SF-181: «Yes» y «No»)", async () => {
    const doc = await PDFDocument.create();
    const page = doc.addPage();
    const field = doc.getForm().createCheckBox("pregunta");
    for (const x of [20, 80]) field.addToPage(page, { x, y: 700, width: 12, height: 12 });
    for (const [i, name] of ["Si", "No"].entries()) {
      const normal = field.acroField.getWidgets()[i].dict.lookup(n("AP"), PDFDict).lookup(n("N"), PDFDict);
      normal.set(n(name), normal.get(n("Yes"))!);
      normal.delete(n("Yes"));
    }
    const file = await infile(doc);
    const { fields } = await inspectForm(file);
    expect(fields[0]).toMatchObject({ type: "radio", options: ["Si", "No"], value: "" });
    expect(fields[0].places.map((p) => p.option)).toEqual(["Si", "No"]);
    const states = async (value: string) => {
      const { bytes } = await applyEdits(file, { fields: { pregunta: value } });
      const out = (await load(bytes)).getForm().getCheckBox("pregunta").acroField;
      return [out.dict.get(n("V")), ...out.getWidgets().map((w) => w.getAppearanceState())].map(String);
    };
    expect(await states("No")).toEqual(["/No", "/Off", "/No"]);
    expect(await states("Si")).toEqual(["/Si", "/Si", "/Off"]);
  });

  it("los importes se ven con el formato del formulario y se guardan como número", async () => {
    const doc = await PDFDocument.create();
    const field = doc.getForm().createTextField("importe");
    field.addToPage(doc.addPage(), { x: 20, y: 700, width: 200, height: 20 });
    action(doc, field, "F", 'AFNumber_Format(2, 2, 0, 0, " \\u20ac", false);');
    const { bytes } = await applyEdits(await infile(doc), { fields: { importe: "1234,5" } });
    const out = (await load(bytes)).getForm().getTextField("importe");
    expect(out.getText()).toBe("1234,5");
    expect(look(out)).toContain(`${hex("1.234,50 ")}80`); // el euro es 0x80 en WinAnsi
  });

  it("solo se redibuja lo que cambia", async () => {
    const doc = await PDFDocument.create();
    const page = doc.addPage();
    for (const [i, name] of ["antes", "ahora"].entries()) {
      const field = doc.getForm().createTextField(name);
      field.setText("Valor");
      field.addToPage(page, {
        x: 20,
        y: 700 - 40 * i,
        width: 200,
        height: 20,
        font: await doc.embedFont(StandardFonts.TimesRoman),
      });
    }
    const file = await infile(doc);
    const { bytes } = await applyEdits(file, { fields: { antes: "Valor", ahora: "Otro" } });
    const form = (await load(bytes)).getForm();
    expect(look(form.getTextField("antes"))).toContain("Times");
    expect(look(form.getTextField("ahora"))).not.toContain("Times");
  });
});

describe("las cuentas del formulario", () => {
  const euros: NumberFormat = { decimals: 2, style: 2, parentheses: false, currency: "", before: false };

  it("se reconocen las de Acrobat sin ejecutar nada", () => {
    expect(sumOf('AFSimple_Calculate("SUM", new Array ("a", "b.c"));')).toEqual({ op: "SUM", names: ["a", "b.c"] });
    expect(sumOf('AFSimple_Calculate("PRD", "cantidad, precio");')).toEqual({
      op: "PRD",
      names: ["cantidad", "precio"],
    });
    expect(sumOf("/** BVCALC base * (1 + iva / 100) - N\\.RET EVCALC **/ event.value = otra;")).toEqual({
      rpn: [{ field: "base" }, 1, { field: "iva" }, 100, "/", "+", "*", { field: "N.RET" }, "-"],
    });
    for (const js of [
      "event.value = 3;",
      "/** BVCALC a b EVCALC **/",
      "/** BVCALC (a EVCALC **/",
      "/** BVCALC a + EVCALC **/",
      "",
    ])
      expect(sumOf(js)).toBeUndefined();
  });

  it("los números se entienden con coma o con punto", () => {
    expect(["1.234,50", "1234,5", "-3,5 €", "(20)", "1 234", "12.345,6"].map((t) => toNumber(t, euros))).toEqual([
      1234.5, 1234.5, -3.5, -20, 1234, 12345.6,
    ]);
    expect(["12.345", "3.5"].map((t) => toNumber(t, euros))).toEqual([12345, 3.5]);
    expect(["1,234.50", "1,234", "0.5"].map((t) => toNumber(t, { ...euros, style: 0 }))).toEqual([1234.5, 1234, 0.5]);
    expect(["", "abc", "12a"].map((t) => toNumber(t))).toEqual([null, null, null]);
    expect(shownText({ number: { ...euros, currency: "€ ", before: true, parentheses: true } }, "-1234567,891")).toBe(
      "(€ 1.234.567,89)",
    );
    expect(shownText({ number: euros }, "pendiente")).toBe("pendiente");
  });

  it("un total de solo lectura se rellena con los importes, y sin importes se queda vacío", async () => {
    const doc = await PDFDocument.create();
    const page = doc.addPage();
    const form = doc.getForm();
    const add = (name: string, y: number) => {
      const field = form.createTextField(name);
      field.addToPage(page, { x: 20, y, width: 200, height: 20 });
      action(doc, field, "F", 'AFNumber_Format(2, 2, 0, 0, "", true);');
      return field;
    };
    add("linea.1", 700);
    add("linea.2", 660);
    const iva = add("iva", 620);
    const total = add("total", 580);
    action(doc, iva, "C", "/** BVCALC linea * 0.21 EVCALC **/");
    action(doc, total, "C", 'AFSimple_Calculate("SUM", new Array("linea", "iva"));');
    for (const field of [iva, total]) field.enableReadOnly();
    const own = add("a mano", 540);
    own.enableReadOnly();
    action(doc, own, "C", "event.value = calculoPropio();");
    form.acroForm.dict.set(n("CO"), doc.context.obj([iva.ref, total.ref]));
    const file = await infile(doc);
    const info = await inspectForm(file);
    expect(info.order).toEqual(["iva", "total"]);
    expect(computeFields(info, {})).toEqual({});
    expect(computeFields(info, { "linea.1": "100", "linea.2": "0,10" })).toEqual({ iva: "21,02", total: "121,12" });
    // El que calcula un script que no entendemos se puede escribir a mano, aunque el formulario lo proteja.
    expect(info.fields.map((f) => [f.name, f.readOnly])).toContainEqual(["a mano", false]);
    const { bytes } = await applyEdits(file, { fields: { "linea.1": "1.000", "linea.2": "", "a mano": "7" } });
    const out = (await load(bytes)).getForm();
    expect(["iva", "total", "a mano"].map((t) => out.getTextField(t).getText())).toEqual(["210", "1210", "7"]);
    expect(look(out.getTextField("total"))).toContain(hex("1.210,00"));
  });
});

describe("lo que se guarda", () => {
  it("al aplanar no asoma lo que el formulario esconde, ni queda dentro del archivo", async () => {
    const doc = await PDFDocument.create();
    const page = doc.addPage();
    const form = doc.getForm();
    for (const [i, name] of ["visible", "oculto"].entries()) {
      const field = form.createTextField(name);
      field.setText(name.toUpperCase());
      field.addToPage(page, { x: 20, y: 700 - 40 * i, width: 200, height: 20 });
    }
    form.getTextField("oculto").acroField.getWidgets()[0].dict.set(n("F"), PDFNumber.of(2));
    const button = form.createButton("restablecer");
    button.addToPage("RESTABLECER", page, { x: 20, y: 500, width: 100, height: 20 });
    button.acroField.getWidgets()[0].dict.set(n("F"), PDFNumber.of(0));
    const file = await infile(doc);
    for (const out of [
      (await applyEdits(file, { flatten: true })).bytes,
      (await runClientTool("aplanar-pdf", [file], { aplanar: "formularios" })).outputs[0].bytes,
    ]) {
      const text = await everything(out);
      expect(text).toContain(hex("VISIBLE"));
      expect(text).not.toContain(hex("OCULTO"));
      expect(text).not.toContain("OCULTO");
      expect(text).not.toContain(hex("RESTABLECER"));
      const flat = await load(out);
      expect(flat.catalog.has(n("AcroForm"))).toBe(false);
      expect(flat.getPage(0).node.Annots()?.size() ?? 0).toBe(0);
    }
  });

  it("una página borrada en el editor no sigue dentro del archivo", async () => {
    const doc = await PDFDocument.create();
    const font = await doc.embedFont(StandardFonts.Helvetica);
    for (const text of ["PUBLICA", "SECRETA"]) doc.addPage().drawText(text, { x: 20, y: 100, font });
    const { bytes } = await applyEdits(await infile(doc), { pages: [{ source: 0 }] });
    const text = await everything(bytes);
    expect(text).toContain(hex("PUBLICA"));
    expect(text).not.toContain(hex("SECRETA"));
  });

  it("se quita el permiso de Adobe Reader, que caduca con el primer cambio, y la capa XFA con sus datos", async () => {
    const doc = await PDFDocument.create();
    const field = doc.getForm().createTextField("nombre");
    field.addToPage(doc.addPage(), { x: 20, y: 700, width: 200, height: 20 });
    const signature = doc.context.register(doc.context.obj({ Type: "Sig", ByteRange: [0, 1, 2, 3] }));
    doc.catalog.set(n("Perms"), doc.context.obj({ UR3: signature }));
    const { dict } = doc.getForm().acroForm;
    dict.set(n("SigFlags"), PDFNumber.of(2));
    dict.set(n("XFA"), doc.context.register(doc.context.flateStream("<datasets>DATO VIEJO</datasets>")));
    const { bytes, notes } = await applyEdits(await infile(doc), { fields: { nombre: "Ana" } });
    const out = await load(bytes);
    expect(out.catalog.has(n("Perms"))).toBe(false);
    expect(out.getForm().acroForm.dict.has(n("SigFlags"))).toBe(false);
    const text = await everything(bytes);
    expect(text).not.toContain("ByteRange");
    expect(text).not.toContain("DATO VIEJO");
    expect(notes).toHaveLength(1);
  });

  it("una casilla sin medidas en su dibujo (mPDF) se marca y se fija con uno nuevo", async () => {
    const doc = await PDFDocument.create();
    const field = doc.getForm().createCheckBox("acepto");
    field.addToPage(doc.addPage(), { x: 20, y: 700, width: 12, height: 12 });
    const normal = field.acroField.getWidgets()[0].dict.lookup(n("AP"), PDFDict).lookup(n("N"), PDFDict);
    normal.set(n("si"), doc.context.register(doc.context.flateStream("q BT /F3 12 Tf (4) Tj ET Q")));
    normal.delete(n("Yes"));
    const file = await infile(doc);
    const kept = (await load((await applyEdits(file, { fields: { acepto: true } })).bytes))
      .getForm()
      .getCheckBox("acepto");
    expect(kept.isChecked()).toBe(true);
    const flat = await load((await applyEdits(file, { fields: { acepto: true }, flatten: true })).bytes);
    const drawn = flat.getPage(0).node.Resources()!.lookup(n("XObject"), PDFDict);
    const stream = drawn.lookup(drawn.keys()[0]) as PDFRawStream;
    expect(stream.dict.lookup(n("BBox"))?.toString()).toBe("[ 0 0 13 13 ]"); // con su borde
    expect(new TextDecoder("latin1").decode(decodePDFRawStream(stream).decode())).not.toContain("/F3");
  });
});
