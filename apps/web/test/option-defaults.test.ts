import { describe, expect, it } from "vitest";

import { parsePageRanges } from "@conversor/client-tools/ranges";

import registry from "../../../packages/registry/registry.json";
import { pageDefault } from "../src/lib/option-defaults";
import type { JsonSchemaProp } from "../src/lib/registry";

const pages: JsonSchemaProp = { type: "string", default: "todas", title: "Páginas" };

describe("valores por defecto en el idioma de la página", () => {
  it("en inglés, los textos libres en español salen en inglés", () => {
    expect(pageDefault(pages, "en")).toBe("all");
    expect(pageDefault({ type: "string", default: "ultima" }, "en")).toBe("last");
    expect(pageDefault({ type: "string", default: "CONFIDENCIAL" }, "en")).toBe("CONFIDENTIAL");
    expect(pageDefault({ type: "string", default: "Hola" }, "en")).toBe("Hello");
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
