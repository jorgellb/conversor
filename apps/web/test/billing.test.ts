import { describe, expect, it } from "vitest";

import { captureOutcome, formatEuros, needsPass, safeReturn } from "../src/lib/billing";

// Pase de 24 h (D-273): qué pide el pase, el precio con el formato de cada idioma y la vuelta tras pagar.
describe("billing", () => {
  it("pide el pase para lo pesado, la IA, el vídeo y la opción de IA encendida", () => {
    expect(needsPass({ costClass: "light", needsVideo: false, aiOption: null }, {})).toBe(false);
    expect(needsPass({ costClass: "heavy", needsVideo: false, aiOption: null }, {})).toBe(true);
    expect(needsPass({ costClass: "ai", needsVideo: false, aiOption: null }, {})).toBe(true);
    expect(needsPass({ costClass: "light", needsVideo: true, aiOption: null }, {})).toBe(true);
    expect(needsPass({ costClass: "light", needsVideo: false, aiOption: "usar_ia" }, { usar_ia: false })).toBe(false);
    expect(needsPass({ costClass: "light", needsVideo: false, aiOption: "usar_ia" }, { usar_ia: true })).toBe(true);
  });

  // D-281: la misma regla que ToolSpec.needs_pass en la API.
  it("sigue las opciones: formatos ligeros, IA optativa y valores por defecto", () => {
    const hub = {
      costClass: "light",
      taskClass: "heavy",
      needsVideo: false,
      aiOption: null,
      lightWhen: [{ formato: ["jpg", "png"] }, { formato: ["txt"], ocr_si_no_hay_texto: [false] }] as Record<
        string,
        unknown[]
      >[],
      schema: { properties: { formato: { default: "docx" }, ocr_si_no_hay_texto: { default: true } } },
    };
    expect(needsPass(hub, {})).toBe(true);
    expect(needsPass(hub, { formato: "jpg" })).toBe(false);
    expect(needsPass(hub, { formato: "txt" })).toBe(true);
    expect(needsPass(hub, { formato: "txt", ocr_si_no_hay_texto: false })).toBe(false);
    const invoice = {
      costClass: "ai",
      taskClass: "light",
      needsVideo: false,
      aiOption: "ia",
      schema: { properties: { ia: { default: false } } },
    };
    expect(needsPass(invoice, {})).toBe(false);
    expect(needsPass(invoice, { ia: true })).toBe(true);
    expect(needsPass({ ...invoice, taskClass: "heavy" }, { ia: false })).toBe(true);
  });

  it("formatea el precio", () => {
    expect(formatEuros(100, "es").replace(/\s/g, " ")).toBe("1 €");
    expect(formatEuros(83, "es").replace(/\s/g, " ")).toBe("0,83 €");
    expect(formatEuros(100, "en")).toBe("€1");
  });

  it("solo vuelve a rutas internas del mismo idioma", () => {
    expect(safeReturn("/es/pdf-a-word", "es")).toBe("/es/pdf-a-word");
    expect(safeReturn("/en/pdf-to-word", "es")).toBeNull();
    expect(safeReturn("https://malo.test/es", "es")).toBeNull();
    expect(safeReturn("//malo.test", "es")).toBeNull();
    expect(safeReturn("/es/../x", "es")).toBeNull();
    expect(safeReturn(null, "es")).toBeNull();
  });

  // Un pago que PayPal rechaza decía «PayPal aún está revisando el pago… el pase se activará solo».
  it("un pago rechazado no se presenta como uno en revisión", () => {
    expect(captureOutcome("paid")).toBe("paid");
    expect(captureOutcome("failed")).toBe("failed");
    expect(captureOutcome("pending")).toBe("pending");
  });
});
