// Lo que se importa de forma estática en la página viaja con ella: pdf-lib y compañía solo van en los workers (D-282).
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { expect, test } from "vitest";

const SRC = resolve(__dirname, "../src");
const TOOLS = resolve(__dirname, "../../../packages/client-tools/src");
const HEAVY = [
  "@cantoo/pdf-lib",
  "@cantoo/fontkit",
  "zxing-wasm",
  "utif2",
  "gifenc",
  "@gltf-transform",
  "@jsquash",
  "@resvg",
];
const IMPORT = /^\s*(?:import|export)\s+(?!type\b)([^;]*?)\s+from\s+["']([^"']+)["']|^\s*import\s+["']([^"']+)["']/gm;

function file(path: string): string | null {
  return (
    ["", ".ts", ".tsx", "/index.ts"].map((ext) => path + ext).find((p) => existsSync(p) && statSync(p).isFile()) ?? null
  );
}

function resolveImport(from: string, spec: string): string | null {
  if (spec.startsWith(".")) return file(resolve(dirname(from), spec));
  if (spec.startsWith("@/")) return file(join(SRC, spec.slice(2)));
  if (spec === "@conversor/client-tools") return file(join(TOOLS, "index"));
  return spec.startsWith("@conversor/client-tools/")
    ? file(join(TOOLS, spec.slice("@conversor/client-tools/".length)))
    : null;
}

function imports(path: string): string[] {
  const found: string[] = [];
  for (const [, what, spec, side] of readFileSync(path, "utf8").matchAll(IMPORT)) {
    const names = what?.trim().startsWith("{")
      ? what
          .replace(/[{}]/g, "")
          .split(",")
          .map((n) => n.trim())
          .filter(Boolean)
      : [];
    if (names.length && names.every((n) => n.startsWith("type "))) continue;
    found.push(spec ?? side);
  }
  return found;
}

/** La librería de `libs` que es `spec` (o un archivo suyo). Su CSS no cuenta: no es código. */
const libOf = (spec: string, libs: readonly string[]) =>
  spec.endsWith(".css") ? undefined : libs.find((h) => spec === h || spec.startsWith(`${h}/`));

function heavyPath(start: string, libs: readonly string[] = HEAVY): string | null {
  const queue: [string, string][] = [[start, start]];
  const seen = new Set([start]);
  while (queue.length) {
    const [path, trail] = queue.shift()!;
    for (const spec of imports(path)) {
      const heavy = libOf(spec, libs);
      if (heavy) return `${trail} > ${heavy}`;
      const next = resolveImport(path, spec);
      if (next && !seen.has(next)) {
        seen.add(next);
        queue.push([next, `${trail} > ${next}`]);
      }
    }
  }
  return null;
}

function walk(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const path = join(dir, e.name);
    if (e.isDirectory()) return e.name === "workers" ? [] : walk(path);
    return /\.tsx?$/.test(e.name) ? [path] : [];
  });
}

test("ninguna página carga las librerías pesadas de los workers", () => {
  expect(
    walk(join(SRC, "components"))
      .map((p) => heavyPath(p))
      .filter(Boolean),
  ).toEqual([]);
  // La prueba ve de verdad el grafo: el worker sí las carga.
  expect(heavyPath(join(SRC, "workers/client-tool.worker.ts"))).toContain("@cantoo/pdf-lib");
});

test("los colores de estado son los que cambian en modo oscuro", () => {
  const fixed = /\b(?:text|border)-(?:red|amber|green|yellow|emerald|orange)-\d+/;
  expect(walk(SRC).filter((p) => p.endsWith(".tsx") && fixed.test(readFileSync(p, "utf8")))).toEqual([]);
});

test("los enlaces no precargan páginas que se generan en cada visita", () => {
  const direct = walk(SRC).filter(
    (p) => !p.endsWith("components/Link.tsx") && /from ["']next\/link["']/.test(readFileSync(p, "utf8")),
  );
  expect(direct).toEqual([]);
});

// Lo que va en el JS de entrada de todas las páginas (cabecera, plantilla de herramienta, portada, 404): ni Better Auth
// (se carga después de hidratar, para el enlace de la cuenta y al pedir el token) ni fflate ni las librerías de las
// vistas de una sola herramienta, que van con next/dynamic o import() (Lighthouse 1.3).
const TEMPLATE_HEAVY = [
  "better-auth",
  "@better-auth",
  "@better-fetch/fetch",
  "fflate",
  "three",
  "konva",
  "react-konva",
  "mermaid",
  "katex",
  "@tiptap",
  "@embedpdf",
  "marked",
  "mammoth",
  "docx",
  "qr-code-styling",
  "pkijs",
  "node-forge",
  "@uppy/core",
];
const isClient = (path: string) => /^\s*(?:\/\/[^\n]*\n\s*)*["']use client["']/.test(readFileSync(path, "utf8"));

/** Primera librería pesada a la que se llega de forma estática desde el código de cliente que cuelga de `start`. */
function clientHeavyPath(start: string): string | null {
  const queue: [string, string, boolean][] = [[start, start, isClient(start)]];
  const seen = new Set([start]);
  while (queue.length) {
    const [path, trail, client] = queue.shift()!;
    for (const spec of imports(path)) {
      const heavy = libOf(spec, TEMPLATE_HEAVY);
      if (heavy && client) return `${trail} > ${heavy}`;
      const next = resolveImport(path, spec);
      if (next && !seen.has(next)) {
        seen.add(next);
        queue.push([next, `${trail} > ${next}`, client || isClient(next)]);
      }
    }
  }
  return null;
}

test("la plantilla de todas las páginas no carga de entrada Better Auth, fflate ni las librerías de las vistas", () => {
  const entries = ["layout.tsx", "page.tsx", "not-found.tsx", "[slug]/page.tsx"].map((p) =>
    join(SRC, "app/[locale]", p),
  );
  expect(entries.map(clientHeavyPath).filter(Boolean)).toEqual([]);
  // La prueba ve de verdad el grafo: la vista de la cuenta, que va aparte, sí carga Better Auth.
  expect(clientHeavyPath(join(SRC, "components/AccountPage.tsx"))).toContain("better-auth");
});

/** El camino de imports estáticos de `start` a alguno de los archivos `targets`, o null. */
function fileTrail(start: string, targets: string[]): string | null {
  const queue: [string, string][] = [[start, start]];
  const seen = new Set([start]);
  while (queue.length) {
    const [path, trail] = queue.shift()!;
    for (const spec of imports(path)) {
      const next = resolveImport(path, spec);
      if (!next || seen.has(next)) continue;
      if (targets.includes(next)) return `${trail} > ${next}`;
      seen.add(next);
      queue.push([next, `${trail} > ${next}`]);
    }
  }
  return null;
}

// Las comprobaciones de los archivos (D-349: vacío, otra extensión, píxeles por la cabecera) van en el worker; la lista
// de archivos solo lee la cabecera de una imagen para su miniatura, con import(). En el trozo de ToolRunner, que llega
// con cada herramienta, eran 3 KB de lo que pesa el lector de cabeceras.
test("la plantilla de herramienta no lleva de entrada las comprobaciones de archivos de client-tools", () => {
  const checks = ["inputs.ts", "sniff.ts", "rasters.ts"].map((f) => join(TOOLS, f));
  const template = ["components/ToolRunner.tsx", "components/FileList.tsx", "components/extras/FileSources.tsx"];
  expect(template.map((f) => fileTrail(join(SRC, f), checks)).filter(Boolean)).toEqual([]);
  // La prueba ve de verdad el grafo: el worker sí llega a ellas.
  expect(fileTrail(join(SRC, "workers/client-tool.worker.ts"), checks)).toMatch(/inputs\.ts|sniff\.ts|rasters\.ts/);
});

// Los visores 3D (D-257): la página trae el caparazón (botón, zona para soltar, controles y el recuadro vacío) y three.js
// llega con import() al elegir un modelo. Antes se cargaba al montar el visor: unos 170 KB comprimidos y una tarea larga
// de casi 200 ms en un móvil, sin haber elegido nada.
test("los visores 3D no cargan three.js hasta que hay un modelo que mostrar", () => {
  const shells = ["Viewer3D.tsx", "GcodeViewer.tsx", "RenderModelView.tsx", "useThreeView.ts"].map((f) =>
    join(SRC, "components/f7", f),
  );
  expect(shells.map(clientHeavyPath).filter(Boolean)).toEqual([]);
  // La prueba ve de verdad el grafo: los trozos que se piden con import() sí lo cargan.
  expect(clientHeavyPath(join(SRC, "components/f7/three-runtime.ts"))).toMatch(/> three$/);
  expect(clientHeavyPath(join(SRC, "components/f7/render-model.ts"))).toMatch(/> three$/);
});

// escribir-pdf: KaTeX (unos 76 KB comprimidos y 265 KB de JS) llega con import() al abrir el panel de fórmulas, al pintar
// la primera fórmula de un documento o al exportar a PDF, que pasa las fórmulas a MathML. Iba en el trozo de la vista:
// Lighthouse móvil 81-85, con 194 KiB de JS sin usar y 580-800 ms de TBT.
test("escribir-pdf no carga KaTeX hasta que hay una fórmula o se exporta", () => {
  const engine = join(SRC, "components/f6/escribir/WriterEngine.tsx");
  expect(heavyPath(engine, ["katex", "@tiptap/extension-mathematics"])).toBeNull();
  // La prueba ve de verdad el grafo: el editor sí llega a TipTap, y la exportación, que va aparte, a KaTeX.
  expect(heavyPath(engine, ["@tiptap/react"])).toMatch(/> @tiptap\/react$/);
  expect(heavyPath(join(SRC, "lib/escribir/merge.ts"), ["katex"])).toMatch(/> katex$/);
});

// escribir-pdf: la vista (barra, panel y hoja vacía, ya en el HTML) no lleva TipTap ni ProseMirror; el editor
// (WriterEngine) llega con import() por partes al quedar ociosa la página o al primer gesto sobre la hoja o la barra.
// Tampoco la exportación, la combinación de correspondencia ni abrir documentos, que van con import() al usarlos. Con
// TipTap en el trozo de la vista: Lighthouse móvil 81-82, TBT 760-800 ms, tareas largas de 200-280 ms.
test("escribir-pdf pinta la barra y la hoja sin TipTap: el editor y las extensiones llegan con import()", () => {
  const view = join(SRC, "components/f6/escribir/WriterView.tsx");
  const deferred = [
    "@tiptap",
    "prosemirror-model",
    "prosemirror-state",
    "prosemirror-view",
    "prosemirror-tables",
    "linkifyjs",
    "katex",
    "docx",
    "marked",
    "mammoth",
    "fflate",
  ];
  expect(heavyPath(view, deferred)).toBeNull();
  const lazy = ["components/f6/escribir/WriterEngine.tsx", "lib/escribir/nodes.ts", "lib/escribir/math.ts"]
    .concat(["html.ts", "merge.ts", "docx.ts", "markdown.ts"].map((f) => `lib/escribir/${f}`))
    .concat(["packages:tarjeta/recipients.ts"])
    .map((f) => (f.startsWith("packages:") ? join(TOOLS, f.slice(9)) : join(SRC, f)));
  expect(fileTrail(view, lazy)).toBeNull();
  // La prueba ve de verdad el grafo: el editor sí llega a las tablas y a las extensiones propias.
  const engine = join(SRC, "components/f6/escribir/WriterEngine.tsx");
  expect(heavyPath(engine, ["@tiptap/extension-table"])).toMatch(/> @tiptap\/extension-table$/);
  expect(fileTrail(engine, [join(SRC, "lib/escribir/nodes.ts")])).toMatch(/nodes\.ts$/);
});

// crear-collage y crear-tarjeta (como los visores 3D, D-339): la página trae la vista previa del lienzo en SVG
// (LazyStage) y Konva llega con import() al poner una foto, seleccionar algo o acercar el puntero o el foco al lienzo.
// Iba en el trozo de las dos vistas por importar una constante de CollageStage: unos 135 KB comprimidos y una tarea
// larga de más de 200 ms en un móvil, sin haber puesto nada (Lighthouse móvil 85-89).
test("crear-collage y crear-tarjeta no cargan Konva hasta que hace falta pintar el lienzo", () => {
  const shells = ["f5/collage/CollageView.tsx", "f6/tarjeta/CardView.tsx", "f5/collage/LazyStage.tsx"].map((f) =>
    join(SRC, "components", f),
  );
  expect(shells.map(clientHeavyPath).filter(Boolean)).toEqual([]);
  // La prueba ve de verdad el grafo: el lienzo, que se pide con import(), sí carga Konva.
  expect(clientHeavyPath(join(SRC, "components/f5/collage/CollageStage.tsx"))).toMatch(/> konva$/);
});
