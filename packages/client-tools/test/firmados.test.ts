import { readFileSync } from "node:fs";

import { PDFDocument } from "@cantoo/pdf-lib";
import { describe, expect, it } from "vitest";

import { isSigned, runClientTool } from "../src/index";
import { nodeRenderer } from "./pdfium-node";

const fixture = (name: string) => new Uint8Array(readFileSync(new URL(`./fixtures/${name}`, import.meta.url)));
const blank = async () => {
  const doc = await PDFDocument.create();
  doc.addPage();
  return doc.save();
};
const image = { formato: "jpg", color: "color", dpi: 72, calidad: 85, paginas: "todas", salida: "una_por_pagina" };

describe("PDF con firma digital (D-370)", () => {
  it("al cambiarlo avisa de que la firma deja de valer, con su nombre", async () => {
    const files = [
      { name: "normal.pdf", bytes: await blank() },
      { name: "Contrato.pdf", bytes: fixture("firmado.pdf") },
    ];
    const res = await runClientTool("girar-pdf", [files[1]], { angulo: "90", paginas: "todas" });
    expect(res.notes.join(" ")).toContain("«Contrato.pdf» lleva una firma digital");
    const en = await runClientTool("eliminar-paginas-pdf", [files[1]], { paginas: "2" }, { locale: "en" });
    expect(en.notes.join(" ")).toContain("“Contrato.pdf” carries a digital signature");
    const none = await runClientTool("girar-pdf", [files[0]], { angulo: "90", paginas: "todas" });
    expect(none.notes.join(" ")).not.toContain("firma");
  });

  it("no la confunde con la marca de Adobe que activa funciones de Reader", async () => {
    const text = (s: string) => new TextEncoder().encode(s);
    expect(isSigned(text("<< /Perms << /UR3 5 0 R >> >> << /Type /Sig /ByteRange [0 1 2 3] >>"))).toBe(false);
    expect(isSigned(text("<< /UR3 5 0 R >> << /ByteRange [0 1 2 3] >> << /ByteRange [0 4 5 6] >>"))).toBe(true);
    expect(isSigned(await blank())).toBe(false);
  });
});

describe("PDF cifrado con un certificado (D-370)", () => {
  const locked = { name: "Acta.pdf", bytes: fixture("cifrado-certificado.pdf") };
  const certificate = { code: "UNSUPPORTED_FORMAT", message: "pdf_certificate:Acta.pdf" };

  it("lo dice, en vez de «dañado» o de pedir una contraseña que no existe", async () => {
    await expect(runClientTool("girar-pdf", [locked], { angulo: "90", paginas: "todas" })).rejects.toMatchObject(
      certificate,
    );
    const encoder = async () => new Uint8Array(1);
    await expect(
      runClientTool("pdf-a-jpg", [locked], image, { renderer: nodeRenderer, encoder }),
    ).rejects.toMatchObject(certificate);
    // Aunque se haya escrito una contraseña.
    await expect(
      runClientTool("girar-pdf", [locked], { angulo: "90", paginas: "todas" }, { passwords: { "Acta.pdf": "x" } }),
    ).rejects.toMatchObject(certificate);
  });

  it("uno dañado sin cifrar sigue siendo un archivo dañado", async () => {
    const broken = { name: "roto.pdf", bytes: new TextEncoder().encode("%PDF-1.7\nnada de nada") };
    await expect(runClientTool("girar-pdf", [broken], { angulo: "90", paginas: "todas" })).rejects.toMatchObject({
      code: "CORRUPT_FILE",
      message: expect.stringMatching(/^pdf_(damaged|no_pages):roto\.pdf$/),
    });
  });
});
