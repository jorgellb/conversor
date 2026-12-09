// Manifiesto de la app instalable por idioma (D-309), con «Compartir» y «Abrir con» (D-310).
import { existsSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { buildManifest } from "../src/lib/manifest";
import { pagePath } from "../src/lib/site";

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
    expect(en.shortcuts?.map((s) => [s.name, s.url])).toEqual([
      ["PDF scanner", "/en/pdf-scanner"],
      ["Merge PDF", "/en/merge-pdf"],
      ["Compress PDF", "/en/compress-pdf"],
    ]);
  });

  it("trae los iconos que piden Android e iOS, y existen", async () => {
    const { icons = [] } = await buildManifest("es");
    expect(icons.map((i) => `${i.sizes} ${i.purpose}`)).toEqual(
      expect.arrayContaining(["192x192 any", "512x512 any", "512x512 maskable"]),
    );
    for (const icon of icons) expect(existsSync(join(__dirname, "../public", icon.src))).toBe(true);
    expect(existsSync(join(__dirname, "../src/app/apple-icon.png"))).toBe(true);
  });

  it("un acceso directo apagado no sale", async () => {
    process.env.TOOL_UNIR_PDF_ENABLED = "false";
    try {
      expect((await buildManifest("es")).shortcuts?.map((s) => s.url)).toEqual([
        "/es/escaner-pdf",
        "/es/comprimir-pdf",
      ]);
    } finally {
      delete process.env.TOOL_UNIR_PDF_ENABLED;
    }
  });

  it("compartir o abrir un archivo con la app lo lleva a convertir-archivo, en su idioma", async () => {
    const [es, en] = await Promise.all([buildManifest("es"), buildManifest("en")]);
    expect(es.share_target).toMatchObject({ action: "/es/compartir", method: "post", enctype: "multipart/form-data" });
    expect(en.share_target?.action).toBe("/en/compartir");
    const accept = [en.share_target?.params.files].flat()[0]?.accept ?? [];
    expect(accept).toEqual(
      expect.arrayContaining(["application/pdf", ".pdf", "image/jpeg", ".jpeg", "video/mp4", "model/stl"]),
    );
    expect(accept).not.toContain("application/json");
    expect(es.file_handlers?.map((h) => h.action)).toEqual([pagePath("es", "convertirArchivo")]);
    expect(en.file_handlers?.map((h) => h.action)).toEqual([pagePath("en", "convertirArchivo")]);
    const types = en.file_handlers![0].accept;
    expect(types["image/jpeg"]).toEqual([".jpg", ".jpeg"]);
    // HEIC necesita el decodificador HEVC, apagado por defecto (D-49): sin él no se ofrece.
    expect(types).not.toHaveProperty("image/heic");
    process.env.HEVC_DECODE_ENABLED = "true";
    try {
      // Con todo encendido, los 34 tipos que declara tienen conversión (si no, alguno está mal escrito o sin herramienta).
      expect(Object.keys((await buildManifest("en")).file_handlers![0].accept)).toHaveLength(34);
    } finally {
      delete process.env.HEVC_DECODE_ENABLED;
    }
    for (const [mime, exts] of Object.entries(types)) {
      expect(mime).toMatch(/^[a-z]+\/[a-z0-9.+-]+$/);
      for (const ext of exts) expect(ext).toMatch(/^\.[a-z0-9]+$/);
    }
  });

  it("sin herramienta para un tipo, la app no se ofrece para abrirlo", async () => {
    process.env.TOOL_3MF_A_STL_ENABLED = "false";
    process.env.TOOL_3MF_A_OBJ_ENABLED = "false";
    try {
      const { file_handlers, share_target } = await buildManifest("es");
      expect(file_handlers![0].accept).not.toHaveProperty("model/3mf");
      expect(file_handlers![0].accept).toHaveProperty("model/stl");
      expect([share_target?.params.files].flat()[0]?.accept).not.toContain(".3mf");
    } finally {
      delete process.env.TOOL_3MF_A_STL_ENABLED;
      delete process.env.TOOL_3MF_A_OBJ_ENABLED;
    }
  });
});
