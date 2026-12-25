import { describe, expect, it } from "vitest";

import { savingOf } from "../src/lib/saving";

const f = (name: string, size: number) => ({ name, size });

describe("«97 % menos» (D-473)", () => {
  it("sale cuando es lo mismo en menos sitio, también en otro formato de foto, sonido o vídeo", () => {
    expect(savingOf("comprimir-pdf", [f("a.pdf", 1000)], [f("a-comprimido.pdf", 400)])).toBe(60);
    expect(savingOf("png-a-webp", [f("a.PNG", 1000)], [f("a.webp", 100)])).toBe(90);
    expect(
      savingOf("redimensionar-imagen", [f("a.jpg", 500), f("b.jpeg", 500)], [f("a.jpg", 100), f("b.jpg", 100)]),
    ).toBe(80);
    expect(savingOf("wav-a-mp3", [f("a.wav", 1000)], [f("a.mp3", 90)])).toBe(91);
    // Varios archivos comprimidos que llegan solo en un ZIP.
    expect(savingOf("comprimir-office", [f("a.docx", 500), f("b.xlsx", 500)], [f("todo.zip", 250)])).toBe(75);
    expect(savingOf("comprimir-imagen", [f("a.png", 1_000_000)], [f("a.png", 10)])).toBe(99);
  });

  it("no sale al crear otra cosa, al juntar ni si no se ahorra", () => {
    expect(savingOf("crear-gif", [f("a.jpg", 1000), f("b.jpg", 1000)], [f("animacion.gif", 100)])).toBe(0);
    expect(savingOf("pdf-a-texto", [f("a.pdf", 1000)], [f("a.txt", 5)])).toBe(0);
    expect(savingOf("unir-pdf", [f("a.pdf", 1000), f("b.pdf", 1000)], [f("unido.pdf", 1900)])).toBe(0);
    expect(savingOf("comprimir-pdf", [f("a.pdf", 1000)], [f("a.pdf", 1000)])).toBe(0);
    expect(savingOf("captura-web", [], [f("a.png", 1000)])).toBe(0);
    expect(savingOf("comprimir-pdf", [f("a.pdf", 1000)], [])).toBe(0);
  });
});
