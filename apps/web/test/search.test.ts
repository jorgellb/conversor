import { describe, expect, it } from "vitest";

import { TOOLS } from "../src/lib/registry";
import { matchScore } from "../src/lib/search";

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
