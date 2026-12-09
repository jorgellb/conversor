// Mensajes de next-intl que viajan en el HTML de cada página (Lighthouse 1.3, D-197): los que solo lee el servidor no
// van a ninguna, y los de la portada y los conversores, solo a su página.
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { pickMessages, SERVER_ONLY_NAMESPACES, VIEW_NAMESPACES } from "../src/components/ViewMessages";

const SRC = resolve(import.meta.dirname, "../src");
const walk = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(join(dir, e.name)) : /\.tsx?$/.test(e.name) ? [join(dir, e.name)] : [],
  );
const client = walk(SRC).filter((p) => /^\s*(?:\/\/[^\n]*\n\s*)*["']use client["']/.test(readFileSync(p, "utf8")));

/** Archivos de cliente que leen ese espacio de nombres con useTranslations. */
const clientUsers = (ns: string) =>
  client
    .filter((p) => new RegExp(`useTranslations\\(["']${ns}[."']`).test(readFileSync(p, "utf8")))
    .map((p) => relative(SRC, p));

describe("mensajes que se mandan al navegador", () => {
  it("ningún componente de cliente usa los textos que solo lee el servidor", () => {
    for (const ns of SERVER_ONLY_NAMESPACES) expect(clientUsers(ns), ns).toEqual([]);
    expect(VIEW_NAMESPACES.filter((ns) => (SERVER_ONLY_NAMESPACES as readonly string[]).includes(ns))).toEqual([]);
  });

  it("los de la portada y los conversores los usa solo su vista, envuelta con los suyos", () => {
    expect(clientUsers("home")).toEqual(["components/ToolExplorer.tsx"]);
    expect(clientUsers("fileConverter")).toEqual(["components/FileConverter.tsx"]);
    expect(clientUsers("converter")).toEqual(["components/ConverterPage.tsx"]);
    const home = readFileSync(join(SRC, "app/[locale]/page.tsx"), "utf8");
    expect(home).toMatch(/<ViewMessages namespaces=\{\["home"\]\}>\s*<ToolExplorer/);
    const statics = readFileSync(join(SRC, "components/StaticPage.tsx"), "utf8");
    expect(statics).toMatch(/<ViewMessages namespaces=\{\["converter"\]\}>\s*<ConverterPage/);
    expect(statics).toMatch(/<ViewMessages namespaces=\{\["fileConverter"\]\}>\s*<FileConverter/);
  });

  it("el layout manda los comunes, sin los de las vistas ni los del servidor", () => {
    for (const locale of ["es", "en"]) {
      const all = JSON.parse(readFileSync(resolve(import.meta.dirname, `../messages/${locale}.json`), "utf8"));
      const common = pickMessages(all);
      for (const ns of [...SERVER_ONLY_NAMESPACES, "home", "fileConverter", "converter"]) {
        expect(all, ns).toHaveProperty(ns);
        expect(common, ns).not.toHaveProperty(ns);
      }
      // Los que sí usa la plantilla siguen ahí; con «home» de vuelta para la portada.
      for (const ns of ["tool", "errors", "result", "nav", "errorPage"]) expect(common, ns).toHaveProperty(ns);
      expect(pickMessages(all, ["home"])).toHaveProperty("home");
      // 21 000 desde los textos de los archivos raros (vacío, cortado, otra extensión, imagen enorme…), que la plantilla
      // tiene que poder enseñar sin pedir nada: cerca de 1 KB más por idioma.
      expect(JSON.stringify(common).length).toBeLessThan(21_000);
    }
  });
});
