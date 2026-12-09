import { describe, expect, it } from "vitest";

import { normalizeLink } from "../src/lib/import-url";

describe("enlace de un archivo (D-298)", () => {
  it("acepta direcciones http y https, también sin el esquema", () => {
    expect(normalizeLink("https://ejemplo.org/a/informe.pdf?v=2")).toBe("https://ejemplo.org/a/informe.pdf?v=2");
    expect(normalizeLink("  http://ejemplo.org/a.pdf ")).toBe("http://ejemplo.org/a.pdf");
    expect(normalizeLink("ejemplo.org/a.pdf")).toBe("https://ejemplo.org/a.pdf");
    expect(normalizeLink("https://www.dropbox.com/s/abc/Año 2026.pdf".replace(" ", "%20"))).toBe(
      "https://www.dropbox.com/s/abc/A%C3%B1o%202026.pdf",
    );
  });

  it("no deja pasar lo que no es la dirección de un archivo en internet", () => {
    for (const text of [
      "",
      "   ",
      "informe",
      "informe.pdf con espacios",
      "ftp://ejemplo.org/a.pdf",
      "file:///etc/passwd",
      "javascript:alert(1)",
      "data:text/plain,hola",
      "https://",
      "http://localhost/a.pdf",
    ]) {
      expect(normalizeLink(text), text).toBeNull();
    }
  });
});
