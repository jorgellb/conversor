import { describe, expect, it } from "vitest";

import { nextTabIndex } from "../src/lib/tabs";

describe("teclado de las pestañas", () => {
  it("las flechas avanzan y retroceden con vuelta", () => {
    expect(nextTabIndex("ArrowRight", 0, 3)).toBe(1);
    expect(nextTabIndex("ArrowDown", 2, 3)).toBe(0);
    expect(nextTabIndex("ArrowLeft", 0, 3)).toBe(2);
    expect(nextTabIndex("ArrowUp", 1, 3)).toBe(0);
  });

  it("Inicio y Fin van a los extremos", () => {
    expect(nextTabIndex("Home", 2, 4)).toBe(0);
    expect(nextTabIndex("End", 0, 4)).toBe(3);
  });

  it("otras teclas, el foco fuera de la lista o una lista vacía no mueven nada", () => {
    expect(nextTabIndex("Enter", 0, 3)).toBe(-1);
    expect(nextTabIndex("Tab", 0, 3)).toBe(-1);
    expect(nextTabIndex("ArrowRight", -1, 3)).toBe(-1);
    expect(nextTabIndex("ArrowRight", 0, 0)).toBe(-1);
  });
});
