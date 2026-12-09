import { describe, expect, it } from "vitest";

import { nameParts, stemOf } from "../src/lib/file-name";

describe("nameParts: el nombre se recorta por el medio", () => {
  it("con un nombre corto, todo el nombre y la extensión, como antes", () => {
    expect(nameParts("uno.pdf")).toEqual(["uno", ".pdf"]);
    expect(nameParts("sin-extension")).toEqual(["sin-extension", ""]);
    expect(nameParts(".htaccess")).toEqual([".htaccess", ""]);
  });

  it("con uno largo, el final del nombre se queda con la extensión: las partes de dividir-pdf se distinguen", () => {
    const a = nameParts("informe trimestral muy largo con un nombre_parte1.pdf");
    const b = nameParts("informe trimestral muy largo con un nombre_parte2.pdf");
    expect(a).toEqual(["informe trimestral muy largo con un nombr", "e_parte1.pdf"]);
    expect(b[1]).toBe("e_parte2.pdf");
    expect(a.join("")).toBe("informe trimestral muy largo con un nombre_parte1.pdf");
  });

  it("no parte un carácter fuera del plano básico", () => {
    const name = "fotos del viaje a la playa 🏖️🏖️🏖️🏖️.jpg";
    const [head, tail] = nameParts(name);
    expect(head + tail).toBe(name);
    expect(tail.endsWith(".jpg")).toBe(true);
    expect(stemOf(name).startsWith(head)).toBe(true);
  });
});
