import { describe, expect, it } from "vitest";

import { parsePageRanges } from "@conversor/client-tools/ranges";

import registry from "../../../packages/registry/registry.json";
import { isPageDefault, pageDefault } from "../src/lib/option-defaults";
import type { JsonSchemaProp } from "../src/lib/registry";

const pages: JsonSchemaProp = { type: "string", default: "todas", title: "Páginas" };

describe("valores por defecto en el idioma de la página", () => {
  it("en inglés, los textos libres en español salen en inglés", () => {
    expect(pageDefault(pages, "en")).toBe("all");
    expect(pageDefault({ type: "string", default: "ultima" }, "en")).toBe("last");
    expect(pageDefault({ type: "string", default: "CONFIDENCIAL" }, "en")).toBe("CONFIDENTIAL");
    expect(pageDefault({ type: "string", default: "Hola" }, "en")).toBe("Hello");
  });

  it("el patrón de las partes de dividir-pdf empieza con los marcadores en inglés en /en", () => {
    const tool = registry.tools.find((t) => t.slug_es === "dividir-pdf");
    const props = (tool?.options_schema?.properties ?? {}) as Record<string, JsonSchemaProp>;
    const prop = props.patron_nombre;
    expect(prop.default).toBe("{nombre}-{n}");
    expect(pageDefault(prop, "en")).toBe("{name}-{n}");
    expect(pageDefault(prop, "es")).toBe("{nombre}-{n}");
    expect(isPageDefault(prop, "{name}-{n}", "en")).toBe(true);
  });

  it("en español, sin idioma o en una lista de valores fijos no cambia nada", () => {
    expect(pageDefault(pages, "es")).toBe("todas");
    expect(pageDefault(pages)).toBe("todas");
    expect(pageDefault({ type: "string", default: "todas", enum: ["todas", "primera"] }, "en")).toBe("todas");
    expect(
      pageDefault({ anyOf: [{ type: "string", enum: ["todas"] }, { type: "null" }], default: "todas" }, "en"),
    ).toBe("todas");
    expect(pageDefault({ type: "integer", default: 3 }, "en")).toBe(3);
    expect(pageDefault({ type: "string" }, "en")).toBeNull();
  });

  it("«all» selecciona las mismas páginas que «todas»", () => {
    expect(parsePageRanges("all", 4)).toEqual(parsePageRanges("todas", 4));
  });

  it("el OCR empieza en inglés en la página en inglés y en español en la española", () => {
    const one: JsonSchemaProp = { type: "array", items: { type: "string" }, default: ["spa"] };
    const two: JsonSchemaProp = { type: "array", items: { type: "string" }, default: ["spa", "eng"] };
    expect(pageDefault(one, "en")).toEqual(["eng"]);
    expect(pageDefault(two, "en")).toEqual(["eng", "spa"]);
    expect(pageDefault(one, "es")).toEqual(["spa"]);
    expect(pageDefault(two, "es")).toEqual(["spa", "eng"]);
    expect(pageDefault(one)).toEqual(["spa"]);
    // El registro no cambia: la API sin idiomas sigue en español.
    expect(one.default).toEqual(["spa"]);
    // Una lista de números (organizar-pdf) o que no empieza en español se queda igual.
    expect(pageDefault({ type: "array", items: { type: "integer" }, default: [1, 2] }, "en")).toEqual([1, 2]);
    expect(pageDefault({ type: "array", items: { type: "string" }, default: ["fra"] }, "en")).toEqual(["fra"]);
  });

  it("las opciones recordadas reconocen el valor inicial aunque sea una lista nueva", () => {
    const langs: JsonSchemaProp = { type: "array", items: { type: "string" }, default: ["spa"] };
    expect(isPageDefault(langs, ["eng"], "en")).toBe(true);
    expect(isPageDefault(langs, ["spa"], "en")).toBe(false);
    expect(isPageDefault(langs, ["spa"], "es")).toBe(true);
    expect(isPageDefault(langs, ["eng", "fra"], "en")).toBe(false);
    expect(isPageDefault(pages, "all", "en")).toBe(true);
    expect(isPageDefault(pages, "1-3", "en")).toBe(false);
    expect(isPageDefault({ type: "string" }, undefined, "en")).toBe(true);
  });

  it("todas las herramientas con OCR del registro empiezan en «eng» en la página en inglés", () => {
    const ocr: string[] = [];
    const left: string[] = [];
    for (const tool of registry.tools) {
      const props = (tool.options_schema?.properties ?? {}) as Record<string, JsonSchemaProp>;
      for (const [key, prop] of Object.entries(props)) {
        if (!Array.isArray(prop.default) || !prop.default.includes("spa")) continue;
        ocr.push(tool.slug_es);
        const value = pageDefault(prop, "en") as string[];
        if (value[0] !== "eng") left.push(`${tool.slug_es}.${key}`);
        expect(pageDefault(prop, "es")).toEqual(prop.default);
      }
    }
    expect(ocr.length).toBeGreaterThanOrEqual(19);
    expect(ocr).toContain("ocr-pdf");
    expect(ocr).toContain("imagen-a-texto");
    expect(left).toEqual([]);
  });

  it("ningún campo de texto libre del registro se queda con «todas» en la página en inglés", () => {
    const left: string[] = [];
    for (const tool of registry.tools) {
      const props = (tool.options_schema?.properties ?? {}) as Record<string, JsonSchemaProp>;
      for (const [key, prop] of Object.entries(props)) {
        const value = pageDefault(prop, "en");
        if (value === "todas" && !prop.enum) left.push(`${tool.slug_es}.${key}`);
      }
    }
    expect(left).toEqual([]);
  });
});
