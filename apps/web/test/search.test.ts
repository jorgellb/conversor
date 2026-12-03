import { describe, expect, it } from "vitest";

import { TOOLS } from "../src/lib/registry";
import { matchScore, suggestFromPath } from "../src/lib/search";

const best = (query: string, locale: "es" | "en" = "es") =>
  TOOLS.map((t) => ({ slug: t.slug_es, s: matchScore(query, { name: locale === "es" ? t.name_es : t.name_en, slug: locale === "es" ? t.slug_es : t.slug_en, summary: "" }) }))
    .filter((x) => x.s > 0).sort((a, b) => b.s - a.s).map((x) => x.slug);

describe("buscador de herramientas (D-277)", () => {
  it.each([["pasar pdf a word", "pdf-a-word"], ["juntar pdf", "unir-pdf"], ["PDF a Word", "pdf-a-word"], ["reducir pdf", "comprimir-pdf"], ["dividir pdf", "dividir-pdf"]])(
    "«%s» encuentra %s", (query, slug) => expect(best(query)[0]).toBe(slug));
  it("«convertir heic» encuentra herramientas de HEIC", () => expect(best("convertir heic").some((s) => s.includes("heic"))).toBe(true));
  it("en inglés", () => expect(best("merge pdf", "en")).toContain("unir-pdf"));
  it("lo que no existe no encaja", () => expect(best("zapatos rojos")).toEqual([]));
});

describe("propuestas de la página de «no encontrada» (D-301)", () => {
  const catalog = (locale: "es" | "en") => TOOLS.filter((t) => !t.canonical_of).map((t) => ({
    slug: locale === "es" ? t.slug_es : t.slug_en,
    name: locale === "es" ? t.name_es : t.name_en,
    summary: locale === "es" ? t.summary_es : t.summary_en,
    extra: locale === "es" ? `${t.name_en} ${t.slug_en}` : `${t.name_es} ${t.slug_es}`,
  }));
  const suggest = (path: string, locale: "es" | "en" = "es") => suggestFromPath(path, catalog(locale)).map((t) => t.slug);
  it.each([
    ["/es/convertir-pdf-a-word-gratis", "pdf-a-word"],
    ["/es/comprmir-pdf", "comprimir-pdf"],
    ["/es/unir-pdf-online", "unir-pdf"],
    ["/es/compress-pdf-online", "comprimir-pdf"],
    ["/es/pdf/a/excel", "pdf-a-excel"],
    ["/es/jpg-a-png-gratis", "jpg-a-png"],
  ])("«%s» propone primero %s", (path, slug) => expect(suggest(path)[0]).toBe(slug));
  it("en inglés, con errata y plural", () => {
    expect(suggest("/en/compres-pdf", "en")[0]).toBe("compress-pdf");
    expect(suggest("/en/merge-pdfs", "en")[0]).toBe("merge-pdf");
  });
  it("solo las cercanas a la mejor", () => expect(suggest("/es/convertir-pdf-a-word-gratis")).toEqual(["pdf-a-word", "word-a-pdf", "word-a-pdf-accesible"]));
  it("nada que proponer", () => {
    expect(suggest("/es/zapatos")).toEqual([]);
    expect(suggest("/es")).toEqual([]);
    expect(suggest("/es/%E0%A4")).toEqual([]);
  });
});
