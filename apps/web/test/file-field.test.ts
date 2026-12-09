import { NextIntlClientProvider } from "next-intl";
import { createElement, type ComponentProps, type ComponentType, type PropsWithChildren } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import en from "../messages/en.json";
import es from "../messages/es.json";
import { FileField } from "../src/components/FileField";

// Sin JSX (las pruebas son .ts): el hijo va como tercer argumento de createElement.
const Provider = NextIntlClientProvider as ComponentType<
  PropsWithChildren<Omit<ComponentProps<typeof NextIntlClientProvider>, "children">>
>;

function render(locale: "es" | "en", props: Partial<Parameters<typeof FileField>[0]> = {}) {
  return renderToStaticMarkup(
    createElement(
      Provider,
      { locale, messages: locale === "es" ? es : en },
      createElement(FileField, { label: "Logotipo", accept: "image/png", onFile: () => {}, ...props }),
    ),
  );
}

describe("campo de un archivo", () => {
  it("el botón y el aviso salen en el idioma de la página, no en el del navegador", () => {
    expect(render("es")).toContain("Elegir archivo");
    expect(render("es")).toContain("Ningún archivo elegido");
    expect(render("en")).toContain("Choose file");
    expect(render("en")).toContain("No file chosen");
  });

  it("el selector nativo queda oculto, con la etiqueta y el botón como nombre y el archivo como descripción", () => {
    const html = render("es");
    const input = html.match(/<input[^>]*>/)![0];
    expect(input).toContain('type="file"');
    expect(input).toContain('class="sr-only"');
    expect(input).toContain('accept="image/png"');
    const [label, button] = input.match(/aria-labelledby="([^"]+)"/)![1].split(" ");
    expect(html).toContain(`id="${label}" class="text-sm">Logotipo<`);
    expect(html).toContain(`id="${button}">Elegir archivo<`);
    const described = input.match(/aria-describedby="([^"]+)"/)![1];
    expect(html).toMatch(new RegExp(`id="${described}"[^>]*>Ningún archivo elegido<`));
  });

  it("enseña el archivo que tiene la vista y se puede desactivar", () => {
    const file = new File(["x"], "logo-de-la-empresa.png", { type: "image/png" });
    const html = render("es", { file, disabled: true });
    expect(html).toContain("logo-de-la-empresa.png");
    expect(html).not.toContain("Ningún archivo elegido");
    expect(html).toContain("data-disabled");
    expect(html.match(/<input[^>]*>/)![0]).toContain("disabled");
  });
});
