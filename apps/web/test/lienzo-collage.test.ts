import { readFileSync } from "node:fs";

import { NextIntlClientProvider } from "next-intl";
import { createElement, type ComponentProps, type ComponentType, type PropsWithChildren } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import es from "../messages/es.json";
import { CollageView } from "../src/components/f5/collage/CollageView";
import { stageScale, stageSizeStyle } from "../src/components/f5/collage/stage-shared";
import { CardView } from "../src/components/f6/tarjeta/CardView";
import { clientSpec, toolBySlugEs } from "../src/lib/registry";

// crear-collage y crear-tarjeta se pintan en el servidor con la vista previa del lienzo (LazyStage): la página en SVG,
// del tamaño que tendrá el lienzo de Konva, que llega después con import() cuando hace falta.

const Provider = NextIntlClientProvider as ComponentType<
  PropsWithChildren<Omit<ComponentProps<typeof NextIntlClientProvider>, "children">>
>;

function render(slug: string, View: ComponentType<{ spec: ReturnType<typeof clientSpec> }>): string {
  const spec = clientSpec(toolBySlugEs(slug)!, "es");
  return renderToStaticMarkup(createElement(Provider, { locale: "es", messages: es }, createElement(View, { spec })));
}

/** El recuadro del lienzo: el elemento con data-collage-stage y lo que lleva dentro. */
function stage(html: string): string {
  const start = html.lastIndexOf("<div", html.indexOf("data-collage-stage"));
  return html.slice(start, html.indexOf("</svg>", start) + 6);
}

describe("lienzo de collage y tarjeta en el servidor", () => {
  it("crear-collage: el recuadro con su nombre y el teclado, y los huecos vacíos en SVG, sin canvas", () => {
    const html = render("crear-collage", CollageView);
    const box = stage(html);
    expect(box).toMatch(/tabindex="0"/);
    expect(box).toMatch(/role="group"/);
    expect(box).toContain(`aria-label="${es.collage.canvas.replace("{n}", "1")}"`);
    expect(box).toContain('data-collage-preview="1"');
    expect(box).toMatch(/viewBox="0 0 210 297"/);
    expect(box).toContain("aspect-ratio:210 / 297");
    // Cuatro huecos grises con su cruz, como los dibuja el lienzo.
    expect(box.match(/fill="#E5E7EB" opacity="0.85"/g)).toHaveLength(4);
    expect(box.match(/stroke="#9CA3AF" stroke-width="1"/g)).toHaveLength(4);
    expect(html).not.toContain("<canvas");
  });

  it("crear-tarjeta: la plantilla con su texto y sus adornos, con letras del sistema (sin descargar las Noto)", () => {
    const html = render("crear-tarjeta", CardView);
    const box = stage(html);
    expect(box).toContain("data-collage-preview");
    expect(box).toMatch(/<text [^>]*font-family="'Noto (Sans|Serif)', (sans-)?serif"/);
    // Una familia con @font-face en el HTML haría que el navegador pidiera su TTF (unos 300 KB) al abrir la página.
    expect(html).not.toMatch(/Noto(Sans|Serif|Mono)Editor/);
    expect(html).not.toContain("<canvas");
    expect(html).not.toContain("animate-pulse");
  });

  it("el CSS de la vista previa da el mismo tamaño que calcula el lienzo", () => {
    // En un móvil de 412 px (recuadro de 380) cabe a lo ancho; en un escritorio de 800 px de alto, a lo alto.
    const css = stageSizeStyle(210, 297);
    expect(css.width).toBe("max(105px, min(max(200px, 100%), calc(max(320px, 78dvh) * 0.70707)))");
    expect(Math.round(210 * stageScale(380, 823, 210, 297))).toBe(380 - 24);
    expect(Math.round(297 * stageScale(1000, 800, 210, 297))).toBe(624);
  });

  it("las vistas no piden las Noto al montar: solo el lienzo de Konva, las que usa la página", () => {
    // Antes, cada vista cargaba al abrirse seis u ocho TTF de unos 300 KB (2,4 MB en crear-collage, 3 MB en la tarjeta).
    for (const file of ["f5/collage/CollageView.tsx", "f6/tarjeta/CardView.tsx", "f5/collage/LazyStage.tsx"])
      expect(readFileSync(new URL(`../src/components/${file}`, import.meta.url), "utf8")).not.toContain("fonts.load");
  });
});
