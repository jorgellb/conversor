import { NextIntlClientProvider } from "next-intl";
import { createElement, type ComponentProps, type ComponentType, type PropsWithChildren } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import es from "../messages/es.json";
import { WriterView } from "../src/components/f6/escribir/WriterView";
import { clientSpec, toolBySlugEs } from "../src/lib/registry";

// escribir-pdf se pinta en el servidor con la barra, el panel y la hoja vacía; el editor (TipTap) llega después con
// import() y sustituye a la hoja vacía, que tiene sus mismas clases y su mismo alto (sin saltos al llegar).

const Provider = NextIntlClientProvider as ComponentType<
  PropsWithChildren<Omit<ComponentProps<typeof NextIntlClientProvider>, "children">>
>;

function render(): string {
  const spec = clientSpec(toolBySlugEs("escribir-pdf")!, "es");
  return renderToStaticMarkup(
    createElement(Provider, { locale: "es", messages: es }, createElement(WriterView, { spec })),
  );
}

describe("escribir-pdf en el servidor", () => {
  const html = render();

  it("la barra con todas sus herramientas, el dictado y la lectura en su sitio", () => {
    expect(html).toContain(`role="toolbar" aria-label="${es.escribir.toolbar}"`);
    for (const key of ["undo", "bold", "table", "formula", "find", "dictation", "readAloud"] as const)
      expect(html).toContain(`aria-label="${es.escribir[key]}"`);
    expect(html).not.toContain("invisible");
  });

  it("la hoja A4 vacía como la pinta el editor, que aún no está", () => {
    expect(html).toMatch(/class="escribir-hoja" data-ajustada="" style="width:793\.7\d*px;min-height:1122\.5\d*px/);
    expect(html).toMatch(
      /<div class="tiptap ProseMirror" role="textbox" aria-multiline="true" aria-label="[^"]+" aria-busy="true" tabindex="0"/,
    );
    expect(html).toContain(`<p class="is-empty is-editor-empty" data-placeholder="${es.escribir.placeholder}">`);
    expect(html).not.toContain("data-escribir-editor");
    expect(html).not.toContain("animate-pulse");
  });

  it("la hoja vacía no pide las Noto del editor (su TTF son 340 KB) hasta que hay texto o se llega a ella", () => {
    // Con una familia con @font-face, el navegador descarga su TTF al pintar aunque solo haya el marcador.
    expect(html).not.toMatch(/Noto(Sans|Serif|Mono)Editor/);
    expect(html).toMatch(/class="escribir-hoja"[^>]*font-family:&quot;Noto Serif&quot;, serif/);
  });

  it("el panel de plantillas, abrir, página, exportar, combinar y versiones", () => {
    for (const key of ["templates", "open", "page", "export", "merge", "versions"] as const)
      expect(html).toContain(`aria-label="${es.escribir[key]}"`);
    expect(html).toContain('data-exportar="pdf"');
  });
});
