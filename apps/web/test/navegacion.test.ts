// Cabecera, pie y páginas generales: comprobaciones sobre el marcado que no necesitan un navegador.
import { readFileSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const read = (...p: string[]) => readFileSync(path.join(import.meta.dirname, "../src", ...p), "utf-8");

describe("selector de idioma", () => {
  const source = read("components/LanguageSwitch.tsx");

  it("toma el nombre accesible del contenido: empieza por el texto visible en cualquier ancho (WCAG 2.5.3)", () => {
    // Con un aria-label fijo («English: …»), en móvil se ve «EN» y ese texto no estaba en el nombre (axe,
    // label-content-name-mismatch, en todas las páginas).
    expect(source).not.toMatch(/aria-label=/);
    expect(source).not.toMatch(/aria-hidden/);
    expect(source).toMatch(/className="lang-long" lang=\{lang\}/);
    expect(source).toMatch(/className="lang-short" lang=\{lang\}/);
    expect(source).toMatch(/className="sr-only">: \{ariaLabel\}/);
  });
});

describe("foco", () => {
  it("la hoja del menú devuelve el foco a «Menú» cuando ya no está inerte, no en el mismo momento de cerrarla", () => {
    const menu = read("components/MegaMenu.tsx");
    // El único sitio que enfoca el botón es la limpieza del efecto que quita `inert`, y después de quitarlo.
    expect(menu.match(/\[data-mm-toggle\]"\)\?\.focus\(\)/g)).toHaveLength(1);
    expect(menu).toMatch(/el\.inert = false;[\s\S]*?refocusToggle\.current[\s\S]*?\[data-mm-toggle\]"\)\?\.focus\(\)/);
  });

  it("el botón de entrar no se deshabilita mientras espera (perdía el foco al fallar)", () => {
    const parts = read("components/AuthParts.tsx");
    expect(parts).toMatch(/disabled=\{!ready\}/);
    expect(parts).toMatch(/aria-disabled=\{busy \|\| undefined\}/);
    expect(parts).toMatch(/if \(busy\) e\.preventDefault\(\)/);
  });
});

describe("submenú sin su lista", () => {
  it("si /api/menu falla, el panel lo dice y deja reintentar (antes se quedaba cargando)", () => {
    const menu = read("components/MegaMenu.tsx");
    expect(menu).toMatch(/\.catch\(\(\) => setFailed\(true\)\)/);
    expect(menu).toMatch(/className="mm-failed" role="alert"/);
    const header = read("components/Header.tsx");
    expect(header).toMatch(/error: t\("menuError"\)/);
    for (const locale of ["es", "en"]) {
      const messages = JSON.parse(readFileSync(path.join(import.meta.dirname, `../messages/${locale}.json`), "utf-8"));
      expect(typeof messages.nav.menuError).toBe("string");
    }
  });
});

describe("estrella de favoritas de las tarjetas", () => {
  it("mide 36 px (era de 18 × 20, encima del enlace de la tarjeta) sin agrandar la tarjeta", () => {
    expect(read("components/ToolExplorer.tsx")).toMatch(/className="-m-2 grid h-9 w-9 place-items-center/);
  });
});

describe("página que no existe", () => {
  it("las rutas que llaman a notFound() dan sus metadatos, para que el título no pase al de la portada al hidratar", () => {
    // El HTML salía con «Página no encontrada», pero la carga de React llevaba los de la ruta (ninguno: el del layout).
    // Los metadatos de /[locale]/[slug] los arma lib/page-metadata.ts.
    expect(read("app/[locale]/[slug]/page.tsx")).toMatch(/return slugMetadata\(/);
    expect(read("lib/page-metadata.ts")).toMatch(/if \(!text\) return notFoundMetadata\(locale\);/);
    expect(read("app/[locale]/[slug]/[...rest]/page.tsx")).toMatch(/generateMetadata[\s\S]*notFoundMetadata\(/);
    expect(read("app/[locale]/not-found.tsx")).toMatch(/return notFoundMetadata\(/);
  });
});
