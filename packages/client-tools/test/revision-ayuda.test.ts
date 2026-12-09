// Defectos encontrados al revisar los textos de ayuda (2026-12-09): el orden de organizar-pdf, los ZIP que no declaraba el
// registro y la contraseña escrita en las opciones de las herramientas que también van al servidor.
import { describe, expect, it } from "vitest";

import { runClientTool } from "../src/index";
import { parsePageOrder } from "../src/ranges";
import { makePdf, widths } from "./helpers";

describe("organizar-pdf: el orden admite rangos", () => {
  it("despliega los rangos, también hacia atrás, y respeta repeticiones", () => {
    expect(parsePageOrder("3, 1-2, 6-4, 3")).toEqual([3, 1, 2, 6, 5, 4, 3]);
    expect(parsePageOrder(" 2 ,, 1 ")).toEqual([2, 1]);
    expect(parsePageOrder("")).toEqual([]);
  });

  it("rechaza con INVALID_OPTIONS lo que no entiende o se sale del documento", () => {
    for (const bad of ["1-3, x", "1-", "-2", "0", "2-0", "1–3", "1.5"])
      expect(() => parsePageOrder(bad), bad).toThrow(expect.objectContaining({ code: "INVALID_OPTIONS" }));
    expect(() => parsePageOrder("1-7", 6)).toThrow(expect.objectContaining({ code: "INVALID_OPTIONS" }));
    // Sin conocer el documento, un rango enorme no llega a desplegarse.
    expect(() => parsePageOrder("1-999999999")).toThrow(expect.objectContaining({ code: "INVALID_OPTIONS" }));
  });

  it("ordena con el texto del formulario y no pierde páginas en silencio", async () => {
    const file = await makePdf("o.pdf", 6);
    const res = await runClientTool("organizar-pdf", [file], { orden: "4-6, 1-3", invertir: false, intercalar: false });
    expect(await widths(res.outputs[0].bytes)).toEqual([3, 4, 5, 0, 1, 2]);
    const back = await runClientTool("organizar-pdf", [file], { orden: "6-1", invertir: false, intercalar: false });
    expect(await widths(back.outputs[0].bytes)).toEqual([5, 4, 3, 2, 1, 0]);
    // Antes, «1-3» se descartaba y el resultado salía solo con las páginas 5 y 6.
    await expect(
      runClientTool("organizar-pdf", [file], { orden: "1-3, cinco, 6", invertir: false, intercalar: false }),
    ).rejects.toMatchObject({ code: "INVALID_OPTIONS" });
    await expect(
      runClientTool("organizar-pdf", [file], { orden: "1-9", invertir: false, intercalar: false }),
    ).rejects.toMatchObject({ code: "INVALID_OPTIONS" });
  });
});
