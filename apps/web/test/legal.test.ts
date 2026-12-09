// Páginas legales (D-304): anclas iguales en los dos idiomas y enlaces que llevan a algún sitio.
import { describe, expect, it } from "vitest";

import { LEGAL, LEGAL_KEYS, parseLegal } from "../src/components/legal";
import { viewOfHash } from "../src/lib/account";
import { STATIC_PAGES } from "../src/lib/site";

const EMAIL = "[a@b.test](mailto:a@b.test)";

function blocks(key: string, locale: "es" | "en") {
  const page = LEGAL[key]?.[locale];
  if (!page) throw new Error(`${key}/${locale} no existe`);
  return parseLegal(page.body("Producto", EMAIL));
}

describe("páginas legales (D-304)", () => {
  it("trocea titulares con ancla y enlaces dentro del texto", () => {
    expect(
      parseLegal([
        "## Tus derechos {#derechos}",
        "Escribe a [a@b.test](mailto:a@b.test) o mira «[Mi cuenta](@cuenta#privacidad)».",
        "## Sin ancla",
      ]),
    ).toEqual([
      { kind: "h2", id: "derechos", text: "Tus derechos" },
      {
        kind: "p",
        pieces: [
          "Escribe a ",
          { label: "a@b.test", href: "mailto:a@b.test" },
          " o mira «",
          { label: "Mi cuenta", href: "@cuenta#privacidad", page: "cuenta", hash: "privacidad" },
          "».",
        ],
      },
      { kind: "h2", text: "Sin ancla" },
    ]);
  });

  it("los corchetes de los datos del titular no son enlaces", () => {
    expect(parseLegal(["[Nombre] · NIF [NIF] · [Domicilio]. Contacto: x."])).toEqual([
      { kind: "p", pieces: ["[Nombre] · NIF [NIF] · [Domicilio]. Contacto: x."] },
    ]);
  });

  it.each(LEGAL_KEYS)("%s: los dos idiomas tienen los mismos apartados y anclas, sin repetir", (key) => {
    const ids = (locale: "es" | "en") =>
      blocks(key, locale)
        .filter((b) => b.kind === "h2")
        .map((b) => (b.kind === "h2" ? b.id : ""));
    expect(ids("es")).toEqual(ids("en"));
    expect(ids("es").every(Boolean)).toBe(true);
    expect(new Set(ids("es")).size).toBe(ids("es").length);
  });

  it.each(LEGAL_KEYS)("%s: cada enlace va a una página que existe (y a una vista de la cuenta que existe)", (key) => {
    for (const locale of ["es", "en"] as const) {
      const links = blocks(key, locale).flatMap((b) =>
        b.kind === "p" ? b.pieces.filter((p) => typeof p !== "string") : [],
      );
      expect(links.some((l) => l.href === "mailto:a@b.test")).toBe(true);
      for (const link of links) {
        if (link.href.startsWith("@")) {
          expect(Object.keys(STATIC_PAGES)).toContain(link.page);
          if (link.page === "cuenta") expect(viewOfHash(`#${link.hash}`)).toBe(link.hash);
        } else {
          expect(link.href).toMatch(/^(https:\/\/|mailto:)/);
        }
      }
    }
  });
});
