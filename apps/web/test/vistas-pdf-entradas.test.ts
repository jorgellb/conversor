// comparar-pdf y buscar-en-pdf (D-349): con un solo archivo o sin texto que buscar, dicen por qué aún no se puede
// empezar, como las demás vistas.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { NextIntlClientProvider } from "next-intl";
import { createElement, type ComponentProps, type ComponentType, type PropsWithChildren } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import en from "../messages/en.json";
import es from "../messages/es.json";
import { CompareView } from "../src/components/f2/CompareView";
import { SearchView } from "../src/components/f2/SearchView";
import { clientSpec, TOOLS } from "../src/lib/registry";

const Provider = NextIntlClientProvider as ComponentType<
  PropsWithChildren<Omit<ComponentProps<typeof NextIntlClientProvider>, "children">>
>;
const render = (locale: "es" | "en", child: ReturnType<typeof createElement>) =>
  renderToStaticMarkup(createElement(Provider, { locale, messages: locale === "es" ? es : en }, child));
const spec = (slug: string) =>
  clientSpec(
    TOOLS.find((t) => t.slug_es === slug)!,
    "es",
  );
const SRC = resolve(import.meta.dirname, "../src/components");

describe("comparar-pdf y buscar-en-pdf con lo que falta", () => {
  it("buscar: el botón está desactivado y dice que falta el PDF", () => {
    const html = render("es", createElement(SearchView, { spec: spec("buscar-en-pdf"), ocrHref: "/es/ocr-pdf" }));
    const button = html.match(/<button type="submit"[^>]*>/)![0];
    expect(button).toContain("disabled");
    expect(button).toContain('aria-describedby="buscar-falta"');
    expect(html).toMatch(/id="buscar-falta"[^>]*>Añade al menos un PDF para buscar en él\.</);
    expect(render("en", createElement(SearchView, { spec: spec("buscar-en-pdf"), ocrHref: "/en/ocr-pdf" }))).toContain(
      "Add at least one PDF to search in.",
    );
  });

  it("buscar: con archivos y sin texto, dice que falta la búsqueda", () => {
    const text = readFileSync(resolve(SRC, "f2/SearchView.tsx"), "utf8");
    expect(text).toContain('!files.length ? t("needFiles") : !query.trim() ? t("needQuery") : ""');
    expect(es.search.needQuery).toBe("Escribe el texto que quieres buscar.");
  });

  it("comparar: sin archivos dice que hacen falta los dos y que empieza sola", () => {
    const html = render("es", createElement(CompareView, { spec: spec("comparar-pdf") }));
    expect(html).toMatch(/role="status"[^>]*>Elige los dos PDF, el original \(A\) y el nuevo \(B\)/);
    expect(render("en", createElement(CompareView, { spec: spec("comparar-pdf") }))).toContain(
      "Choose both PDFs, the original (A) and the new one (B)",
    );
    const text = readFileSync(resolve(SRC, "f2/CompareView.tsx"), "utf8");
    expect(text).toContain('!fa && !fb ? t("needBoth") : !fa ? t("needA") : !fb ? t("needB") : ""');
  });
});
