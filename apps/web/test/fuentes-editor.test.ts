// Las Noto del editor (D-355): en pantalla un WOFF2 latino con `unicode-range` y la TTF completa de respaldo; la
// exportación (pdf-lib/fontkit, en el worker) sigue incrustando la TTF. Los WOFF2 y fuentes-editor.css los genera
// scripts/subset_fonts.py (`--comprobar` dice si están al día con las TTF).
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const APP = join(__dirname, "..");
const FONTS = join(APP, "public/fonts");
const CSS = readFileSync(join(APP, "src/app/fuentes-editor.css"), "utf8");
const GLOBALS = readFileSync(join(APP, "src/app/globals.css"), "utf8");
const SCRIPT = readFileSync(join(APP, "../../scripts/subset_fonts.py"), "utf8");
const WORKER = readFileSync(join(APP, "src/workers/client-tool.worker.ts"), "utf8");

/** El UNICODE_RANGE del script: las cadenas entre paréntesis, juntas. */
const SCRIPT_RANGE = [.../^UNICODE_RANGE = \(([\s\S]*?)\n\)/m.exec(SCRIPT)![1].matchAll(/"([^"]*)"/g)]
  .map((m) => m[1])
  .join("");
const VERSION = Number(/^VERSION = (\d+)$/m.exec(SCRIPT)![1]);
/** Tope por WOFF2: hoy pesan 27-38 KiB; uno mayor querría decir que el subconjunto ha crecido sin querer. */
const MAX_WOFF2 = 40 * 1024;

type Face = { family: string; url: string; format: string; weight: string; style: string; range: string };

const FACES: Face[] = [...CSS.matchAll(/@font-face\s*\{([^}]*)\}/g)].map(([, body]) => {
  const prop = (name: string) => new RegExp(`${name}:\\s*([^;]+);`).exec(body)?.[1].trim() ?? "";
  const src = /url\("([^"]+)"\) format\("([^"]+)"\)/.exec(prop("src"))!;
  return {
    family: prop("font-family").replace(/"/g, ""),
    url: src[1],
    format: src[2],
    weight: prop("font-weight"),
    style: prop("font-style"),
    range: prop("unicode-range"),
  };
});

function ranges(value: string): [number, number][] {
  return value.split(",").map((part) => {
    const [start, end = start] = part.trim().replace(/^U\+/, "").split("-");
    return [parseInt(start, 16), parseInt(end, 16)];
  });
}

const covers = (value: string, char: string) =>
  ranges(value).some(([start, end]) => char.codePointAt(0)! >= start && char.codePointAt(0)! <= end);

describe("fuentes del editor en pantalla", () => {
  it("cada familia, peso y estilo: primero la TTF y después el WOFF2 latino, con el rango del script", () => {
    expect(FACES).toHaveLength(20);
    for (let i = 0; i < FACES.length; i += 2) {
      const [ttf, woff2] = [FACES[i], FACES[i + 1]];
      // El navegador mira primero la última regla: si la TTF fuera detrás, la bajaría siempre.
      expect(ttf.format).toBe("truetype");
      expect(woff2.format).toBe("woff2");
      expect([woff2.family, woff2.weight, woff2.style]).toEqual([ttf.family, ttf.weight, ttf.style]);
      expect(woff2.url).toBe(ttf.url.replace(/\.ttf$/, `.latin-v${VERSION}.woff2`));
      expect(woff2.range).toBe(SCRIPT_RANGE);
      expect(ttf.range).not.toBe("");
    }
    expect(new Set(FACES.map((f) => f.family))).toEqual(
      new Set(["NotoSansEditor", "NotoSerifEditor", "NotoMonoEditor"]),
    );
  });

  it("el WOFF2 lleva lo que se escribe en español, inglés y las lenguas de Europa occidental y central", () => {
    for (const char of "aZ09áéíóúüñÑçÇàèòâêôãõäöüßæøåœŒłŁčšžŽőűğışȘțĳ¿¡«»“”„‘’‚—–…•·‰€£¥₹™№°ºª½⅓×÷−ﬁ́  ")
      expect(covers(SCRIPT_RANGE, char), `U+${char.codePointAt(0)!.toString(16)}`).toBe(true);
    // Fuera: griego y cirílico, que tiran de la TTF.
    for (const char of "αΩжЯ") expect(covers(SCRIPT_RANGE, char)).toBe(false);
  });

  it("la TTF de respaldo cubre lo que tiene y el WOFF2 no: ni el latín, ni un emoji, ni un carácter chino la descargan", () => {
    const woff2 = ranges(SCRIPT_RANGE);
    for (const face of FACES.filter((f) => f.format === "truetype")) {
      for (const char of "αжǅ") expect(covers(face.range, char), face.url).toBe(true);
      for (const char of "🎉😀中あ한✓aé€“") expect(covers(face.range, char), `${face.url} ${char}`).toBe(false);
      // Sin solaparse: document.fonts.load(fuente, texto) baja toda regla cuyo rango toque el texto, aunque haya otra
      // que ya lo cubra (Chromium y Firefox), y el lienzo del collage pide así sus letras.
      for (const [start, end] of ranges(face.range))
        for (const [from, to] of woff2)
          expect(end < from || start > to, `${face.url} U+${start.toString(16)}`).toBe(true);
    }
  });

  it("los WOFF2 existen, son WOFF2 y pesan menos del tope; no quedan los de otra versión", () => {
    const woff2 = FACES.filter((f) => f.format === "woff2");
    for (const face of woff2) {
      const file = join(FONTS, face.url.replace(/^\/fonts\//, ""));
      expect(readFileSync(file).subarray(0, 4).toString("latin1"), face.url).toBe("wOF2");
      expect(statSync(file).size, face.url).toBeLessThan(MAX_WOFF2);
    }
    const onDisk = readdirSync(FONTS).filter((f) => f.endsWith(".woff2"));
    expect(onDisk.sort()).toEqual(woff2.map((f) => f.url.replace(/^\/fonts\//, "")).sort());
    // La licencia (OFL 1.1, sin nombres reservados) va en la misma carpeta.
    expect(readFileSync(join(FONTS, "OFL.txt"), "utf8")).toContain("SIL Open Font License, Version 1.1");
  });

  it("globals.css las importa y no declara otras", () => {
    expect(GLOBALS).toContain('@import "./fuentes-editor.css";');
    expect(GLOBALS).not.toMatch(/Noto(Sans|Serif|Mono)Editor/);
  });
});

describe("fuentes de la exportación", () => {
  it("el worker incrusta las TTF completas, las mismas de respaldo en pantalla", () => {
    expect(WORKER).toContain("download(`/fonts/${file}.ttf`)");
    expect(WORKER).not.toMatch(/\.woff2/);
    const files = [...WORKER.matchAll(/^\s+(?:regular|bold|italic|bolditalic): "([\w-]+)",$/gm)].map((m) => m[1]);
    expect(new Set(files)).toEqual(
      new Set(FACES.filter((f) => f.format === "truetype").map((f) => f.url.slice(7, -4))),
    );
    for (const file of files) expect(existsSync(join(FONTS, `${file}.ttf`)), file).toBe(true);
  });

  it("el service worker guarda /fonts/ (TTF y WOFF2) la primera vez, como recurso inmutable", () => {
    const sw = readFileSync(join(APP, "public/sw.js"), "utf8");
    expect(sw).toMatch(/const immutable = [^;]*url\.pathname\.startsWith\("\/fonts\/"\)/);
  });
});
