// Manifiesto de la app instalable por idioma (D-309).
import { existsSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { buildManifest } from "../src/lib/manifest";

describe("manifiesto", () => {
  it("cada idioma arranca en el suyo, con sus textos y accesos directos, y es la misma app", async () => {
    const [es, en] = await Promise.all([buildManifest("es"), buildManifest("en")]);
    expect(es.start_url).toBe("/es");
    expect(en.start_url).toBe("/en");
    expect(es.lang).toBe("es");
    expect(en.lang).toBe("en");
    expect(en.id).toBe(es.id);
    expect(en.description).toMatch(/PDF/);
    expect(en.description).not.toBe(es.description);
    expect(es.shortcuts?.map((s) => s.url)).toEqual(["/es/escaner-pdf", "/es/unir-pdf", "/es/comprimir-pdf"]);
    expect(en.shortcuts?.map((s) => [s.name, s.url])).toEqual([["PDF scanner", "/en/pdf-scanner"], ["Merge PDF", "/en/merge-pdf"], ["Compress PDF", "/en/compress-pdf"]]);
  });

  it("trae los iconos que piden Android e iOS, y existen", async () => {
    const { icons = [] } = await buildManifest("es");
    expect(icons.map((i) => `${i.sizes} ${i.purpose}`)).toEqual(expect.arrayContaining(["192x192 any", "512x512 any", "512x512 maskable"]));
    for (const icon of icons) expect(existsSync(join(__dirname, "../public", icon.src))).toBe(true);
    expect(existsSync(join(__dirname, "../src/app/apple-icon.png"))).toBe(true);
  });

  it("un acceso directo apagado no sale", async () => {
    process.env.TOOL_UNIR_PDF_ENABLED = "false";
    try {
      expect((await buildManifest("es")).shortcuts?.map((s) => s.url)).toEqual(["/es/escaner-pdf", "/es/comprimir-pdf"]);
    } finally {
      delete process.env.TOOL_UNIR_PDF_ENABLED;
    }
  });
});
