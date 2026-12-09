import { describe, expect, it } from "vitest";

import { EXAMPLES, EXAMPLE_KEYS, draftToShow, isExample } from "../src/lib/mermaid-examples";

describe("borrador del editor de Mermaid", () => {
  it("sin borrador, abre el diagrama de flujo del idioma de la página", () => {
    expect(draftToShow(null, "en")).toBe(EXAMPLES.en.flowchart);
    expect(draftToShow("", "es")).toBe(EXAMPLES.es.flowchart);
  });

  it("un ejemplo sin tocar sale en el idioma de la página, no en el que se guardó", () => {
    for (const key of EXAMPLE_KEYS) {
      expect(draftToShow(EXAMPLES.es[key], "en")).toBe(EXAMPLES.en[key]);
      expect(draftToShow(EXAMPLES.en[key], "es")).toBe(EXAMPLES.es[key]);
    }
  });

  it("lo que escribió la persona se respeta tal cual", () => {
    const own = "flowchart LR\n  Borrador --> Viejo";
    expect(isExample(own)).toBe(false);
    expect(draftToShow(own, "en")).toBe(own);
    const edited = `${EXAMPLES.es.flowchart}\n    X --> Y`;
    expect(draftToShow(edited, "en")).toBe(edited);
  });

  it("los ejemplos de los dos idiomas se reconocen como ejemplos", () => {
    expect(EXAMPLE_KEYS.every((k) => isExample(EXAMPLES.es[k]) && isExample(EXAMPLES.en[k]))).toBe(true);
  });
});
