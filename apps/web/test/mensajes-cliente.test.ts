// Mensajes de next-intl que viajan en el HTML de cada página (Lighthouse 1.3, D-197): los que solo lee el servidor no
// van a ninguna; los de la portada, los conversores y las vistas, solo a su página, y los de la plantilla de herramienta,
// solo a las páginas que la pintan.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  FILE_SOURCE_NAMESPACES,
  pickMessages,
  SERVER_ONLY_NAMESPACES,
  SHARED_TOOL_KEYS,
  TOOL_NAMESPACES,
  TOOL_DETAILS,
  VIEW_DETAILS,
  VIEW_NAMESPACES,
} from "../src/components/ViewMessages";

const SRC = resolve(import.meta.dirname, "../src");
const CLIENT_TOOLS = resolve(import.meta.dirname, "../../../packages/client-tools/src");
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

const file = (base: string) =>
  ["", ".ts", ".tsx", "/index.ts", "/index.tsx"]
    .map((ext) => base + ext)
    .find((p) => existsSync(p) && statSync(p).isFile());

function resolveSpec(from: string, spec: string): string | undefined {
  if (spec.startsWith(".")) return file(resolve(dirname(from), spec));
  if (spec.startsWith("@/")) return file(join(SRC, spec.slice(2)));
  if (spec === "@conversor/client-tools") return file(join(CLIENT_TOOLS, "index"));
  if (spec.startsWith("@conversor/client-tools/"))
    return file(join(CLIENT_TOOLS, spec.slice("@conversor/client-tools/".length)));
  return undefined;
}

/** De LazyViews, cada vista con su archivo: quien importa una vista no carga las demás. */
const LAZY_VIEWS = join(SRC, "components/LazyViews.tsx");
const lazyTargets = new Map(
  [...readFileSync(LAZY_VIEWS, "utf8").matchAll(/export const (\w+) = dynamic\(\s*\(\) =>\s*import\("([^"]+)"\)/g)].map(
    ([, name, spec]) => [name, resolveSpec(LAZY_VIEWS, spec)!],
  ),
);

/** Lo que importa un archivo, de forma estática o con import(); de LazyViews, solo las vistas que nombra. */
function importsOf(path: string): string[] {
  const src = readFileSync(path, "utf8");
  const out: string[] = [];
  for (const [, what, spec] of src.matchAll(
    /(?:^|\n)\s*(?:import|export)\s+(?!type\s)([^;]*?)\s+from\s+["']([^"']+)["']/g,
  )) {
    const target = resolveSpec(path, spec);
    if (!target) continue;
    if (target !== LAZY_VIEWS) out.push(target);
    else
      for (const name of what.replace(/[{}]/g, "").split(",")) {
        const view = lazyTargets.get(name.trim());
        if (view) out.push(view);
      }
  }
  for (const [, spec] of src.matchAll(/import\(\s*["']([^"']+)["']\s*\)/g)) {
    const target = resolveSpec(path, spec);
    if (target && target !== LAZY_VIEWS) out.push(target);
  }
  return out;
}

/** Espacio de nombres → archivos que lo leen, en todo lo que cuelga de `entry` (relativo a src). */
function namespacesFrom(entry: string): Map<string, Set<string>> {
  const found = new Map<string, Set<string>>();
  const seen = new Set<string>();
  const stack = [join(SRC, entry)];
  while (stack.length) {
    const path = stack.pop()!;
    if (seen.has(path)) continue;
    seen.add(path);
    for (const [, ns] of readFileSync(path, "utf8").matchAll(/useTranslations\(\s*["']([A-Za-z0-9]+)/g)) {
      if (!found.has(ns)) found.set(ns, new Set());
      found.get(ns)!.add(relative(SRC, path));
    }
    stack.push(...importsOf(path));
  }
  return found;
}

/** Los de la plantilla que lee lo que cuelga de `entry`, con quién los lee. */
const templateFrom = (entry: string) =>
  Object.fromEntries(
    [...namespacesFrom(entry)]
      .filter(([ns]) => (TOOL_NAMESPACES as readonly string[]).includes(ns))
      .map(([ns, files]) => [ns, [...files].sort()]),
  );

describe("mensajes que se mandan al navegador", () => {
  it("ningún componente de cliente usa los textos que solo lee el servidor", () => {
    for (const ns of SERVER_ONLY_NAMESPACES) expect(clientUsers(ns), ns).toEqual([]);
    expect(VIEW_NAMESPACES.filter((ns) => (SERVER_ONLY_NAMESPACES as readonly string[]).includes(ns))).toEqual([]);
    expect(TOOL_NAMESPACES.filter((ns) => (VIEW_NAMESPACES as readonly string[]).includes(ns))).toEqual([]);
  });

  it("los de la portada y los conversores los usa solo su vista, envuelta con los suyos", () => {
    expect(clientUsers("home")).toEqual(["components/ToolExplorer.tsx"]);
    expect(clientUsers("fileConverter")).toEqual(["components/FileConverter.tsx"]);
    expect(clientUsers("converter")).toEqual(["components/ConverterPage.tsx"]);
    const home = readFileSync(join(SRC, "app/[locale]/page.tsx"), "utf8");
    expect(home).toMatch(/<ViewMessages namespaces=\{\["home"\]\}>\s*<ToolExplorer/);
    const statics = readFileSync(join(SRC, "components/StaticPage.tsx"), "utf8");
    expect(statics).toMatch(
      /<ViewMessages namespaces=\{\["converter", \.\.\.FILE_SOURCE_NAMESPACES\]\}>\s*<ConverterPage/,
    );
    expect(statics).toMatch(
      /<ViewMessages namespaces=\{\["fileConverter", \.\.\.FILE_SOURCE_NAMESPACES\]\}>\s*<FileConverter/,
    );
  });

  // La portada, los apartados, los precios, la cuenta, la ayuda… recibían 18 KB (7 KB comprimidos) de textos de la
  // plantilla de herramienta que no pintan. Si una de ellas empieza a leerlos, tiene que envolverse con ViewMessages.
  it("las páginas que no pintan la plantilla no leen sus textos, salvo la estrella de favoritos", () => {
    const pages = [
      "app/[locale]/layout.tsx",
      "app/[locale]/page.tsx",
      "app/[locale]/not-found.tsx",
      "app/[locale]/error.tsx",
      "components/CategoryPage.tsx",
      "components/PricingPage.tsx",
      "components/billing/PassCheckout.tsx",
      "components/AccountPage.tsx",
      "components/AdminPage.tsx",
      "components/AuthPage.tsx",
      "components/PasswordPage.tsx",
      "components/CreatePdfPage.tsx",
      "components/HelpPage.tsx",
      "components/ContactPage.tsx",
      "components/LegalPage.tsx",
    ];
    const star = { tool: ["components/ToolExplorer.tsx"] };
    for (const page of pages) {
      const read = templateFrom(page);
      expect(read, page).toEqual(Object.keys(read).length ? star : {});
    }
    // Lo que lee la estrella es lo que el layout deja de la plantilla.
    const explorer = readFileSync(join(SRC, "components/ToolExplorer.tsx"), "utf8");
    expect(explorer.match(/useTranslations\("tool"\)/g)).toHaveLength(1);
    const starSrc = explorer.slice(
      explorer.indexOf("export function FavoriteStar"),
      explorer.indexOf("\nfunction List"),
    );
    expect(starSrc).toContain('useTranslations("tool")');
    expect([...new Set([...starSrc.matchAll(/\bt\("(\w+)"/g)].map((m) => m[1]))].sort()).toEqual(
      [...(SHARED_TOOL_KEYS.tool ?? [])].sort(),
    );
    // La prueba ve de verdad el grafo: la herramienta y sus vistas sí los leen.
    expect(Object.keys(templateFrom("app/[locale]/[slug]/page.tsx")).sort()).toEqual([...TOOL_NAMESPACES].sort());
  });

  it("las que la pintan la reciben: la herramienta entera, los conversores y la página del firmante", () => {
    const tool = readFileSync(join(SRC, "app/[locale]/[slug]/page.tsx"), "utf8");
    expect(tool).toMatch(
      /<ViewMessages namespaces=\{\[\.\.\.TOOL_NAMESPACES, \.\.\.\(VIEW_OF\[tool\.slug_es\] \?\? \[\]\)\]\} tool=\{tool\.slug_es\}>/,
    );
    // La valoración del final (Feedback) también lee «tool»: dentro del mismo proveedor.
    expect(tool.indexOf("<Feedback")).toBeGreaterThan(tool.indexOf("<ViewMessages namespaces={[...TOOL_NAMESPACES"));
    expect(tool.indexOf("<Feedback")).toBeLessThan(tool.lastIndexOf("</ViewMessages>"));
    const statics = readFileSync(join(SRC, "components/StaticPage.tsx"), "utf8");
    expect(statics).toMatch(
      /<ViewMessages namespaces=\{TOOL_NAMESPACES\}>\s*<div[^>]*>[\s\S]*?<ToolRunner[\s\S]*?<\/ViewMessages>/,
    );
    expect(statics).toMatch(/<ViewMessages namespaces=\{\["signerPage", "editor", "errors", "tool"\]\}>\s*<SignerPage/);
    // Y lo que leen cabe en lo que reciben.
    for (const view of ["components/ConverterPage.tsx", "components/FileConverter.tsx"])
      expect(Object.keys(templateFrom(view)).sort(), view).toEqual([...FILE_SOURCE_NAMESPACES].sort());
    expect(Object.keys(templateFrom("components/sign/SignerPage.tsx")).sort()).toEqual(["errors", "tool"]);
  });

  it("el layout manda los comunes, sin los de las vistas, la plantilla ni el servidor", () => {
    for (const locale of ["es", "en"]) {
      const all = JSON.parse(readFileSync(resolve(import.meta.dirname, `../messages/${locale}.json`), "utf8"));
      const common = pickMessages(all);
      for (const ns of [...SERVER_ONLY_NAMESPACES, ...TOOL_NAMESPACES, "home", "fileConverter", "converter"])
        expect(all, ns).toHaveProperty(ns);
      for (const ns of [...SERVER_ONLY_NAMESPACES, "home", "fileConverter", "converter"])
        expect(common, ns).not.toHaveProperty(ns);
      for (const ns of TOOL_NAMESPACES.filter((ns) => !SHARED_TOOL_KEYS[ns])) expect(common, ns).not.toHaveProperty(ns);
      for (const ns of ["nav", "errorPage"]) expect(common, ns).toHaveProperty(ns);
      expect(Object.keys(common.tool as object)).toEqual(SHARED_TOOL_KEYS.tool);
      // La herramienta, con la plantilla entera, el mismo objeto (React no lo repite si otro proveedor ya lo mandó).
      const tool = pickMessages(all, TOOL_NAMESPACES);
      for (const ns of TOOL_NAMESPACES.filter((ns) => ns !== "errors")) expect(tool[ns], ns).toBe(all[ns]);
      expect(pickMessages(all, ["home"])).toHaveProperty("home");
      // Comunes de 19,7 KB a unos 2 KB: el menú, la página de error y la estrella de favoritos.
      expect(JSON.stringify(common).length).toBeLessThan(3_000);
      // Con la plantilla, el tope de antes (21 000 desde los textos de los archivos raros, D-349; 21 500 desde los que dice
      // el recuadro de la vista previa, D-362; 21 650 desde los minutos que faltan, D-427; 21 750 desde los GIF animados, D-433;
      // 22 000 desde los dos del tamaño máximo de WEBP, D-440; 21 500 desde que los errores de una sola vista van con ella,
      // D-455).
      expect(JSON.stringify(tool).length).toBeLessThan(21_500);
    }
  });

  it("los errores que solo da una vista van a su página y a ninguna otra", () => {
    const all = JSON.parse(readFileSync(resolve(import.meta.dirname, "../messages/es.json"), "utf8"));
    const details = (extra: string[]) =>
      (pickMessages(all, extra).errors as { details: Record<string, string> }).details;
    const own = [...Object.values(VIEW_DETAILS), ...Object.values(TOOL_DETAILS)].flat();
    const template = details([...TOOL_NAMESPACES]);
    expect(Object.keys(all.errors.details).filter((k) => !(k in template))).toEqual(
      Object.keys(all.errors.details).filter((k) => own.includes(k)),
    );
    // Quién los lanza: solo el archivo de esa vista, y su herramienta recibe los textos de la vista.
    const from: Record<string, [file: string, slug: string]> = {
      cropImage: ["recortarimagen.ts", "recortar-imagen"],
      zonesImage: ["censurarimagen.ts", "censurar-imagen"],
      turnImage: ["girarimagen.ts", "girar-imagen"],
      splitImage: ["dividirimagen.ts", "dividir-imagen"],
      markImage: ["marcaimagen.ts", "marca-de-agua-imagen"],
      visor3d: ["gcode3d.ts", "visor-gcode"],
    };
    expect(Object.keys(from).sort()).toEqual(Object.keys(VIEW_DETAILS).sort());
    const sources = walk(CLIENT_TOOLS).map((p) => [relative(CLIENT_TOOLS, p), readFileSync(p, "utf8")] as const);
    const page = readFileSync(join(SRC, "app/[locale]/[slug]/page.tsx"), "utf8");
    for (const [ns, keys] of Object.entries(VIEW_DETAILS)) {
      const got = details([...TOOL_NAMESPACES, ns]);
      for (const key of keys) {
        expect(got[key], key).toBe(all.errors.details[key]);
        const users = sources.filter(([, src]) => new RegExp(`["\`]${key}\\b`).test(src)).map(([p]) => p);
        expect(users, key).toEqual([from[ns][0]]);
      }
      expect(page).toMatch(new RegExp(`"${from[ns][1]}": \\["${ns}"\\]`));
    }
    // Y los de una herramienta sin vista propia, igual: solo los lanza su archivo y solo van a su página.
    const office = ["officepackage.ts", "officecrypto.ts"];
    const files: Record<string, string[]> = {
      "crear-gif": ["creargif.ts"],
      "poster-en-varias-hojas": ["poster.ts"],
      "comprimir-office": office,
      "desbloquear-office": office,
      "proteger-office": [...office, "clavesoffice.ts"],
    };
    expect(Object.keys(files).sort()).toEqual(Object.keys(TOOL_DETAILS).sort());
    expect(page).toContain("tool={tool.slug_es}>");
    for (const [slug, keys] of Object.entries(TOOL_DETAILS)) {
      const got = (pickMessages(all, TOOL_NAMESPACES, slug).errors as { details: Record<string, string> }).details;
      for (const key of keys) {
        expect(got[key], key).toBe(all.errors.details[key]);
        const users = sources.filter(([, src]) => new RegExp(`["\`]${key}\\b`).test(src)).map(([p]) => p);
        expect(users.length, key).toBeGreaterThan(0);
        expect(files[slug], key).toEqual(expect.arrayContaining(users));
      }
    }
  });
});
