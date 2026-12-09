import { describe, expect, it } from "vitest";

import { answerAnnouncement, enterSends, pageList } from "../src/lib/chat-text";

const labels = { assistant: "Respuesta", pages: (list: string) => `Páginas: ${list}` };

describe("chat-pdf: textos", () => {
  it("agrupa las páginas seguidas", () => {
    expect(pageList([])).toBe("");
    expect(pageList([2])).toBe("2");
    expect(pageList([1, 2, 3, 5, 8, 9])).toBe("1–3, 5, 8–9");
  });

  it("anuncia la respuesta entera con sus páginas", () => {
    expect(answerAnnouncement({ content: " Vence el 31 de marzo. ", pages: [2, 3] }, labels)).toBe(
      "Respuesta: Vence el 31 de marzo. Páginas: 2–3",
    );
    expect(answerAnnouncement({ content: "Sin citas." }, labels)).toBe("Respuesta: Sin citas.");
    expect(answerAnnouncement({ content: "  ", pages: [1] }, labels)).toBe("");
  });

  it("Intro envía solo con teclado físico y sin IME ni Mayúsculas", () => {
    const enter = { key: "Enter", shiftKey: false, isComposing: false };
    expect(enterSends(enter, false)).toBe(true);
    expect(enterSends({ ...enter, shiftKey: true }, false)).toBe(false);
    expect(enterSends({ ...enter, isComposing: true }, false)).toBe(false);
    expect(enterSends(enter, true)).toBe(false);
    expect(enterSends({ ...enter, key: "a" }, false)).toBe(false);
  });
});
