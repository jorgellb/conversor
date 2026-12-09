// Errores de las herramientas del navegador (D-336): cada código y cada detalle con forma de clave que puede lanzar
// packages/client-tools tiene su texto en es y en en `errors` de apps/web/messages, y la web lo enseña traducido.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import en from "../messages/en.json";
import es from "../messages/es.json";
import { detailText, detailValues, errorText, toolErrorParts } from "../src/lib/error-text";

const SRC = join(__dirname, "../../../packages/client-tools/src");
const KEY_RE = /^([a-z][a-z0-9_]*)(:|$)/;
// Detalles con forma de clave que traduce su propia vista (tarjeta, factura) o que solo sirven para el registro (como
// LOG_DETAILS de core/errors.py): con ellos se ve el texto del código o el de la vista.
const HANDLED_ELSEWHERE = new Set([
  "tarjeta_no_cabe",
  "tarjeta_qr_largo",
  "glyphs",
  "logotipo",
  "factura",
  "xlsx",
  "bgcode_block",
  "bgcode_deflate",
  "bgcode_heatshrink",
  "bgcode_size",
]);

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return name.endsWith(".ts") && !name.endsWith(".test.ts") ? [path] : [];
  });
}

/** Código y principio fijo del detalle de cada `new ToolError(...)` de client-tools. */
function thrown(): { where: string; code: string; detail: string | null }[] {
  const out: { where: string; code: string; detail: string | null }[] = [];
  const re = /new ToolError\(\s*"([A-Z_]+)"\s*(?:,\s*(?:"([^"]*)"|`([^`$]*)))?/g;
  for (const file of sources(SRC)) {
    const text = readFileSync(file, "utf8");
    for (const m of text.matchAll(re)) {
      const line = text.slice(0, m.index).split("\n").length;
      out.push({ where: `${file.slice(SRC.length + 1)}:${line}`, code: m[1], detail: m[2] ?? m[3] ?? null });
    }
  }
  return out;
}

const fieldsOf = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
const translator = (messages: typeof es) =>
  createTranslator({ locale: "es", messages, namespace: "errors" }) as unknown as Parameters<typeof errorText>[0];

describe("errorText", () => {
  const te = translator(es);

  it("el texto del servidor manda", () => {
    expect(errorText(te, "INVALID_OPTIONS", "rotate_90", "Texto del servidor")).toBe("Texto del servidor");
  });

  it("traduce el detalle con sus valores, como message() del servidor", () => {
    expect(errorText(te, "INVALID_OPTIONS", "booklet_sides:3")).toBe(
      "Para deshacer un folleto, el PDF tiene que tener un número par de páginas (cada hoja escaneada por las dos caras); este tiene 3.",
    );
    expect(errorText(te, "INVALID_OPTIONS", "page_missing:12>10")).toBe(
      "La página 12 no existe: el documento tiene 10.",
    );
    expect(errorText(te, "LIMIT_EXCEEDED", "file_mb:>20")).toBe(
      "El archivo pasa de 20 MB, el máximo para esta herramienta.",
    );
  });

  it("sin texto para el detalle (un nombre de archivo, una nota del registro), el del código", () => {
    expect(errorText(te, "CORRUPT_FILE", "informe.pdf")).toBe(es.errors.CORRUPT_FILE);
    expect(errorText(te, "CORRUPT_FILE", "documento")).toBe(es.errors.CORRUPT_FILE);
    expect(errorText(te, "INVALID_OPTIONS", "Página fuera de rango")).toBe(es.errors.INVALID_OPTIONS);
    expect(errorText(te, "NO_EXISTE")).toBe(es.errors.INTERNAL);
  });

  it("separa need, max y pages como el servidor", () => {
    expect(detailValues("12>10")).toEqual({ need: "12", max: "10", pages: "12>10" });
    expect(detailValues(">25")).toEqual({ need: "", max: "25", pages: ">25" });
    expect(detailValues("3")).toEqual({ need: "3", max: "", pages: "3" });
  });

  it("lee el código y el detalle de un error de herramienta", () => {
    const err = Object.assign(new Error("rotate_90"), { code: "INVALID_OPTIONS" });
    expect(toolErrorParts(err)).toEqual({ code: "INVALID_OPTIONS", detail: "rotate_90" });
    expect(toolErrorParts(new Error("x"))).toEqual({ code: "INTERNAL" });
    // Al abrir un archivo, un fallo sin código es un archivo que no se puede leer.
    expect(toolErrorParts(new Error("x"), "CORRUPT_FILE")).toEqual({ code: "CORRUPT_FILE" });
    expect(toolErrorParts("x")).toEqual({ code: "INTERNAL" });
  });

  it("detailText solo da texto para un detalle conocido", () => {
    expect(detailText(te, "file_mb:>5")).toBe("El archivo pasa de 5 MB, el máximo para esta herramienta.");
    expect(detailText(te, "worker")).toBeNull();
    expect(detailText(te, "Nombre de campo repetido: a")).toBeNull();
    expect(detailText(te)).toBeNull();
  });
});

describe("textos de los errores de client-tools", () => {
  const all = thrown();
  const keys = new Set(
    all.flatMap(({ detail }) => {
      const m = KEY_RE.exec(detail ?? "");
      return m ? [m[1]] : [];
    }),
  );

  it("encuentra los errores en el código fuente", () => {
    expect(all.length).toBeGreaterThan(150);
    expect(keys.has("booklet_sides")).toBe(true);
  });

  it("cada código tiene texto en es y en en", () => {
    const missing = all.filter(({ code }) => !(code in es.errors) || !(code in en.errors)).map((e) => e.where);
    expect(missing).toEqual([]);
  });

  it("cada detalle con forma de clave tiene texto en es y en en", () => {
    const missing = all
      .filter(({ detail }) => {
        const m = KEY_RE.exec(detail ?? "");
        return m && !HANDLED_ELSEWHERE.has(m[1]) && !(m[1] in es.errors.details && m[1] in en.errors.details);
      })
      .map(({ where, detail }) => `${where}: ${detail}`);
    expect(missing).toEqual([]);
  });

  it("no sobran textos y los dos idiomas usan los mismos valores", () => {
    expect(Object.keys(en.errors.details).sort()).toEqual(Object.keys(es.errors.details).sort());
    expect(Object.keys(es.errors.details).filter((k) => !keys.has(k))).toEqual([]);
    for (const [key, text] of Object.entries(es.errors.details)) {
      expect(fieldsOf(text), key).toEqual(fieldsOf(en.errors.details[key as keyof typeof en.errors.details]));
      expect(
        fieldsOf(text).every((f) => ["need", "max", "pages"].includes(f)),
        key,
      ).toBe(true);
    }
  });

  it("cada texto sale entero con valores de muestra", () => {
    for (const messages of [es, en]) {
      const te = translator(messages);
      for (const key of Object.keys(messages.errors.details)) {
        const text = errorText(te, "INVALID_OPTIONS", `${key}:7>5`);
        expect(text, key).not.toMatch(/[{}]|errors\./);
        expect(text, key).not.toBe(messages.errors.INVALID_OPTIONS);
      }
    }
  });
});
