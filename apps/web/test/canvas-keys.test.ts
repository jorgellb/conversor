import { describe, expect, it } from "vitest";

import { BIG_STEP, canvasKeyAction, handleZone, roundBox, SMALL_STEP } from "../src/lib/canvas-keys";

describe("teclado de los editores sobre lienzo", () => {
  it("las flechas mueven un punto y, con Mayúsculas, diez", () => {
    expect(canvasKeyAction({ key: "ArrowRight" })).toEqual({ kind: "move", dx: SMALL_STEP, dy: 0, first: true });
    expect(canvasKeyAction({ key: "ArrowUp", shiftKey: true })).toEqual({
      kind: "move",
      dx: 0,
      dy: -BIG_STEP,
      first: true,
    });
    expect(canvasKeyAction({ key: "ArrowLeft" })).toMatchObject({ dx: -1, dy: 0 });
    expect(canvasKeyAction({ key: "ArrowDown" })).toMatchObject({ dx: 0, dy: 1 });
  });

  it("una tecla mantenida no es la primera pulsación (un solo paso para deshacer)", () => {
    expect(canvasKeyAction({ key: "ArrowDown", repeat: true })).toMatchObject({ kind: "move", first: false });
    expect(canvasKeyAction({ key: "ArrowDown", altKey: true, repeat: true }, { resizable: true })).toMatchObject({
      kind: "resize",
      first: false,
    });
  });

  it("Alt + flechas cambian el tamaño solo si el objeto lo permite", () => {
    expect(canvasKeyAction({ key: "ArrowRight", altKey: true }, { resizable: true })).toEqual({
      kind: "resize",
      dw: 1,
      dh: 0,
      first: true,
    });
    expect(canvasKeyAction({ key: "ArrowUp", altKey: true, shiftKey: true }, { resizable: true })).toMatchObject({
      dw: 0,
      dh: -10,
    });
    // Sin tamaño (una nota, un trazo): Alt + flecha no hace nada, tampoco mover por sorpresa.
    expect(canvasKeyAction({ key: "ArrowRight", altKey: true })).toBeNull();
  });

  it("Supr y Retroceso borran; Escape quita la selección", () => {
    expect(canvasKeyAction({ key: "Delete" })).toEqual({ kind: "delete" });
    expect(canvasKeyAction({ key: "Backspace" })).toEqual({ kind: "delete" });
    expect(canvasKeyAction({ key: "Escape" })).toEqual({ kind: "deselect" });
  });

  it("Intro y F2 editan solo lo que tiene texto", () => {
    expect(canvasKeyAction({ key: "Enter" }, { editable: true })).toEqual({ kind: "edit" });
    expect(canvasKeyAction({ key: "F2" }, { editable: true })).toEqual({ kind: "edit" });
    expect(canvasKeyAction({ key: "Enter" })).toBeNull();
    // Mayúsculas + Intro queda para añadir a la selección.
    expect(canvasKeyAction({ key: "Enter", shiftKey: true }, { editable: true })).toBeNull();
  });

  it("deja pasar Ctrl/Cmd (deshacer, copiar), Tab y las letras", () => {
    expect(canvasKeyAction({ key: "ArrowRight", ctrlKey: true })).toBeNull();
    expect(canvasKeyAction({ key: "Delete", metaKey: true })).toBeNull();
    expect(canvasKeyAction({ key: "z", ctrlKey: true })).toBeNull();
    expect(canvasKeyAction({ key: "Tab" })).toBeNull();
    expect(canvasKeyAction({ key: "a" })).toBeNull();
    expect(canvasKeyAction({ key: "Delete", altKey: true })).toBeNull();
  });

  it("redondea la posición y el tamaño para anunciarlos", () => {
    expect(roundBox({ x: 10.4, y: 20.6, width: 99.5, height: 0.2 })).toEqual({ x: 10, y: 21, w: 100, h: 0 });
  });

  it("las asas tienen al menos 24 px de pantalla, 32 con el dedo, en unidades del lienzo", () => {
    expect(handleZone(1, false)).toBe(24);
    expect(handleZone(1, true)).toBe(32);
    // Una página de 595 pt que ocupa 390 px en el móvil: cada píxel mide 1,53 pt.
    expect(handleZone(595 / 390, true)).toBeCloseTo(48.8, 1);
  });
});
