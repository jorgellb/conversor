import { NextIntlClientProvider } from "next-intl";
import { createElement, type ComponentProps, type ComponentType, type PropsWithChildren } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import es from "../messages/es.json";
import { GcodeViewer } from "../src/components/f7/GcodeViewer";
import { RenderModelView } from "../src/components/f7/RenderModelView";
import { Viewer3D } from "../src/components/f7/Viewer3D";
import { clientSpec, toolBySlugEs } from "../src/lib/registry";

// Los visores 3D se pintan en el servidor (D-257): su código no toca three.js ni WebGL hasta que hay un modelo, así que
// el HTML trae ya el botón, la zona para soltar, los controles y el recuadro del lienzo, del mismo alto que tendrá.

const Provider = NextIntlClientProvider as ComponentType<
  PropsWithChildren<Omit<ComponentProps<typeof NextIntlClientProvider>, "children">>
>;

function render(slug: string, View: ComponentType<{ spec: ReturnType<typeof clientSpec> }>): string {
  const spec = clientSpec(toolBySlugEs(slug)!, "es");
  return renderToStaticMarkup(createElement(Provider, { locale: "es", messages: es }, createElement(View, { spec })));
}

describe("visores 3D en el servidor", () => {
  it("visor-3d: botón, selector de archivos, aviso para soltar y el recuadro del lienzo, sin lienzo aún", () => {
    const html = render("visor-3d", Viewer3D);
    expect(html).toContain("data-visor-open");
    expect(html).toMatch(/<input[^>]*type="file"[^>]*data-visor-input/);
    expect(html).toContain(es.visor3d.drop);
    expect(html).toContain("h-[min(70svh,40rem)] min-h-80");
    expect(html).toMatch(/<div class="h-full w-full" data-visor-canvas="true"><\/div>/);
    expect(html).not.toContain("<canvas");
    expect(html).not.toContain(es.visor3d.loading);
  });

  it("visor-gcode: lo mismo, con los deslizadores de capas desactivados hasta tener un archivo", () => {
    const html = render("visor-gcode", GcodeViewer);
    expect(html).toMatch(/<input[^>]*type="file"[^>]*data-gcode-input/);
    expect(html).toContain(es.visor3d.dropGcode);
    expect(html).toMatch(/<input[^>]*type="range"[^>]*disabled=""[^>]*data-gcode-top/);
    expect(html).not.toContain("<canvas");
  });

  it("render-modelo-3d: selector, opciones y el botón de renderizar desactivado", () => {
    const html = render("render-modelo-3d", RenderModelView);
    expect(html).toMatch(/<input[^>]*type="file"[^>]*data-render-input/);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*data-render-run/);
  });
});
