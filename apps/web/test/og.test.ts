// Imagen al compartir un enlace (D-311).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { CATEGORY_COLORS, clip, ogImage } from "../src/lib/og";
import { CATEGORIES } from "../src/lib/registry";

describe("imagen al compartir", () => {
  it("cada categoría tiene el color de la web", () => {
    const css = readFileSync(join(__dirname, "../src/app/globals.css"), "utf8");
    const light = css.slice(0, css.indexOf("prefers-color-scheme: dark"));
    for (const id of [...CATEGORIES.map((c) => c.id), "convert"]) {
      const hex = new RegExp(`--c-${id}:\\s*(#[0-9a-f]{6})`, "i").exec(light)?.[1];
      expect(CATEGORY_COLORS[id], id).toBe(hex);
    }
  });

  it("recorta la descripción por palabras", () => {
    expect(clip("Corta.")).toBe("Corta.");
    const long =
      "Une varios PDF en uno solo, en el orden que quieras, con marcadores para cada archivo y sin subir nada al servidor porque se hace en tu navegador.";
    const cut = clip(long, 80);
    expect(cut.length).toBeLessThanOrEqual(80);
    expect(cut.endsWith("…")).toBe(true);
    expect(long.startsWith(cut.slice(0, -1))).toBe(true);
    expect(cut).not.toMatch(/[\s,]…$/);
  });

  it("dibuja un PNG de 1200 × 630 con las fuentes de la web", async () => {
    const res = await ogImage({
      site: "Producto Demo",
      title: "Comprimir PDF",
      description: "Reduce el peso de tus PDF sin perder calidad.",
      eyebrow: { text: "PDF", color: CATEGORY_COLORS.pdf },
      note: { text: "Tu archivo no sale de tu dispositivo.", ok: true },
    });
    const png = Buffer.from(await res.arrayBuffer());
    expect(res.headers.get("content-type")).toBe("image/png");
    expect(png.subarray(1, 4).toString()).toBe("PNG");
    expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([1200, 630]);
  });
});
