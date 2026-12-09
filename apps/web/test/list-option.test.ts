import { describe, expect, it } from "vitest";

import { formatListOption, isInvalidListValue, parseListOption } from "../src/lib/list-option";

describe("campos de lista del formulario de opciones", () => {
  it("una lista de números admite rangos (el orden de organizar-pdf)", () => {
    expect(parseListOption("3, 1-2, 6-4", true)).toEqual([3, 1, 2, 6, 5, 4]);
    expect(parseListOption("", true)).toEqual([]);
  });

  it("lo que no se entiende no se descarta: viaja como texto y el campo se marca", () => {
    // Antes «1-3» se quitaba sin avisar y esas páginas desaparecían del PDF.
    for (const text of ["1-3, siete", "1-", "4,", "1–3"]) {
      const value = parseListOption(text, true);
      if (text === "4,") {
        expect(value).toEqual([4]);
        continue;
      }
      expect(value).toBe(text);
      expect(isInvalidListValue(value)).toBe(true);
      expect(formatListOption(value)).toBe(text);
    }
  });

  it("una lista de textos se separa por comas, como los idiomas del OCR", () => {
    expect(parseListOption("spa, eng,", false)).toEqual(["spa", "eng"]);
    expect(isInvalidListValue(["spa"])).toBe(false);
  });

  it("los valores por defecto, recordados o de un enlace se muestran separados por comas", () => {
    expect(formatListOption([3, 1, 2])).toBe("3, 1, 2");
    expect(formatListOption(null)).toBe("");
  });
});
