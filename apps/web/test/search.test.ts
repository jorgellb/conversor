import { describe, expect, it } from "vitest";

import { TOOLS } from "../src/lib/registry";
import { findTools, matchScore, suggestFromPath, vocabulary } from "../src/lib/search";
import { searchIndex } from "../src/lib/search-index";

const best = (query: string, locale: "es" | "en" = "es") =>
  TOOLS.map((t) => ({
    slug: t.slug_es,
    s: matchScore(query, {
      name: locale === "es" ? t.name_es : t.name_en,
      slug: locale === "es" ? t.slug_es : t.slug_en,
      summary: "",
    }),
  }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s)
    .map((x) => x.slug);

describe("buscador de herramientas (D-277)", () => {
  it.each([
    ["pasar pdf a word", "pdf-a-word"],
    ["juntar pdf", "unir-pdf"],
    ["PDF a Word", "pdf-a-word"],
    ["reducir pdf", "comprimir-pdf"],
    ["dividir pdf", "dividir-pdf"],
  ])("«%s» encuentra %s", (query, slug) => expect(best(query)[0]).toBe(slug));
  it("«convertir heic» encuentra herramientas de HEIC", () =>
    expect(best("convertir heic").some((s) => s.includes("heic"))).toBe(true));
  it("en inglés", () => expect(best("merge pdf", "en")).toContain("unir-pdf"));
  it("lo que no existe no encaja", () => expect(best("zapatos rojos")).toEqual([]));
});

describe("propuestas de la página de «no encontrada» (D-301)", () => {
  const catalog = (locale: "es" | "en") =>
    TOOLS.filter((t) => !t.canonical_of).map((t) => ({
      slug: locale === "es" ? t.slug_es : t.slug_en,
      name: locale === "es" ? t.name_es : t.name_en,
      summary: locale === "es" ? t.summary_es : t.summary_en,
      extra: locale === "es" ? `${t.name_en} ${t.slug_en}` : `${t.name_es} ${t.slug_es}`,
    }));
  const suggest = (path: string, locale: "es" | "en" = "es") =>
    suggestFromPath(path, catalog(locale)).map((t) => t.slug);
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
  it("solo las cercanas a la mejor", () =>
    expect(suggest("/es/convertir-pdf-a-word-gratis")).toEqual(["pdf-a-word", "word-a-pdf", "word-a-pdf-accesible"]));
  it("nada que proponer", () => {
    expect(suggest("/es/zapatos")).toEqual([]);
    expect(suggest("/es")).toEqual([]);
    expect(suggest("/es/%E0%A4")).toEqual([]);
  });
  it("las palabras que no son del catálogo no cuentan, ni como principio ni dentro de otra", () => {
    // Antes: «no» → «Normalizar volumen»; «not» → «Anotar PDF» y «Keynote a PDF».
    expect(suggest("/es/no-existe")).toEqual([]);
    expect(suggest("/en/does-not-exist", "en")).toEqual([]);
    expect(suggest("/es/no-existe-unir-pdf")[0]).toBe("unir-pdf");
  });
});

describe("buscador de la cabecera (D-312)", () => {
  const es = searchIndex("es");
  const en = searchIndex("en");
  const find = (query: string, index = es) => findTools(query, index.tools, 8);
  it.each([
    ["comprmir pdf", "comprimir-pdf", "comprimir pdf"],
    ["pdf a wrod", "pdf-a-word", "pdf a word"],
    ["unri pdf", "unir-pdf", "unir pdf"],
  ])("«%s» corrige la errata y encuentra %s", (query, id, corrected) => {
    const found = find(query);
    expect(found.tools[0]?.id).toBe(id);
    expect(found.corrected).toBe(corrected);
  });
  it("sin errata no dice que corrige, y lo que no existe no encuentra nada", () => {
    expect(find("unir pdf")).toMatchObject({ corrected: null });
    expect(find("unir pdf").tools[0].id).toBe("unir-pdf");
    expect(find("zapatos rojos")).toEqual({ tools: [], corrected: null });
  });
  it("en inglés, con la dirección y el nombre en inglés", () => {
    const found = find("compres pdf", en);
    expect(found.tools[0]).toMatchObject({ id: "comprimir-pdf", href: "/en/compress-pdf", name: "Compress PDF" });
  });
  it("busca también por los formatos y por el nombre de los alias", () => {
    expect(find("pub").tools.map((t) => t.id)).toContain("publisher-a-pdf");
    expect(es.tools.some((t) => t.id === "pub-a-pdf")).toBe(false);
    expect(find("docx").tools.length).toBeGreaterThan(0);
  });
  it.each([
    "redactar",
    "tachar",
    "ocultar datos",
    "anonimizar",
    "redact",
    "censurar",
    "tapar datos",
    "redac",
    "redctar pdf",
  ])("«%s» encuentra «Censurar PDF», que se llamaba «Redactar PDF»", (query) =>
    expect(find(query).tools.find((t) => t.id === "redactar-pdf")).toMatchObject({
      name: "Censurar PDF",
      href: "/es/censurar-pdf",
    }),
  );
  it("«redactar» también es escribir", () =>
    expect(find("redactar").tools.map((t) => t.id)).toEqual(["redactar-pdf", "escribir-pdf"]));
  it("sin las apagadas, y las más usadas existen", () => {
    expect(es.tools.some((t) => t.id === "heic-a-pdf")).toBe(false);
    expect(es.popular).toEqual([
      "comprimir-pdf",
      "unir-pdf",
      "word-a-pdf",
      "pdf-a-word",
      "jpg-a-pdf",
      "pdf-a-jpg",
      "ocr-pdf",
      "dividir-pdf",
    ]);
    expect(vocabulary(es.tools).has("comprimir")).toBe(true);
  });
});
