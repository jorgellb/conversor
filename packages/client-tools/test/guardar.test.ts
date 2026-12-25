// Guardar y leer PDF de muchos objetos sin esperas ni búsquedas de más (D-435).
import { PDFCrossRefStream, PDFDocument, PDFName, PDFRef } from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { loadPdf, savePdf } from "../src/common";
import { runClientTool } from "../src/index";

describe("PDF de muchos objetos", () => {
  it("la tabla de objetos queda en orden aunque lleguen salteados o repetidos", () => {
    const table = PDFCrossRefStream.create({ get: () => undefined, set: () => undefined } as never);
    const entries = (table as unknown as { entries: { ref: PDFRef; offset?: number }[] }).entries;
    entries.length = 0;
    [5, 1, 9, 3, 9, 2, 10, 4].forEach((n, i) => table.addUncompressedEntry(PDFRef.of(n), i));
    expect(entries.map((e) => e.ref.objectNumber)).toEqual([1, 2, 3, 4, 5, 9, 9, 10]);
    expect(entries.filter((e) => e.ref.objectNumber === 9).map((e) => e.offset)).toEqual([2, 4]); // el último, detrás
  });

  it("60 000 objetos se guardan y se vuelven a leer en segundos", async () => {
    const doc = await PDFDocument.create();
    const page = doc.addPage([200, 200]);
    const refs = Array.from({ length: 60_000 }, (_, n) => doc.context.register(doc.context.obj({ N: n })));
    page.node.set(PDFName.of("Datos"), doc.context.obj(refs));
    const start = performance.now();
    const bytes = await savePdf(doc);
    const again = await loadPdf({ name: "a.pdf", bytes });
    expect(performance.now() - start).toBeLessThan(8_000);
    expect(again.context.enumerateIndirectObjects().length).toBeGreaterThan(60_000);
  }, 60_000);

  it("dividir por tamaño: los trozos más largos que caben, sin guardar uno por cada página", async () => {
    const doc = await PDFDocument.create();
    for (let i = 0; i < 400; i += 1) {
      const page = doc.addPage([200, 200]);
      // Páginas de peso muy distinto, de 1 a 9 KB que no se pueden comprimir.
      const noise = Uint8Array.from(
        { length: 1000 * (1 + ((i * 7) % 9)) },
        (_, k) => (Math.imul(k + i * 9001, 2654435761) >>> 13) & 255,
      );
      page.node.set(PDFName.of("Datos"), doc.context.register(doc.context.stream(noise, {})));
    }
    const file = { name: "a.pdf", bytes: await savePdf(doc) };
    const limit = 100 * 1024;
    const options = { modo: "tamano", tamano_mb: 100 / 1024, n: 1, dividir_despues: "", patron_nombre: "{nombre}-{n}" };
    const start = performance.now();
    const { outputs } = await runClientTool("dividir-pdf", [file], options);
    expect(performance.now() - start).toBeLessThan(15_000);
    const parts = outputs.filter((o) => o.name.endsWith(".pdf"));
    const counts = await Promise.all(parts.map(async (o) => (await loadPdf(o)).getPageCount()));
    expect(counts.reduce((a, b) => a + b)).toBe(400);
    parts.forEach((o) => expect(o.bytes.length).toBeLessThanOrEqual(limit));
    // Ninguno admitía la página siguiente, que como mucho pesa 9 KB.
    parts.slice(0, -1).forEach((o) => expect(o.bytes.length).toBeGreaterThan(limit - 11 * 1024));
  }, 60_000);
});
