// chat-pdf: textos que se calculan a partir de la conversación (sin React, para probarlos aparte).

/** Páginas como las escribe una persona: «1–3, 5, 8–9». */
export function pageList(pages: number[]): string {
  if (!pages.length) return "";
  const out: string[] = [];
  let start = pages[0];
  let prev = pages[0];
  for (const p of [...pages.slice(1), Number.NaN]) {
    if (p === prev + 1) {
      prev = p;
      continue;
    }
    out.push(start === prev ? String(start) : `${start}–${prev}`);
    start = p;
    prev = p;
  }
  return out.join(", ");
}

/**
 * Lo que se anuncia al lector de pantalla cuando termina una respuesta: la respuesta entera de una vez, con sus
 * páginas. Mientras llega por trozos no se anuncia nada (cada trozo interrumpía al anterior y se oía a saltos).
 */
export function answerAnnouncement(
  answer: { content: string; pages?: number[] },
  labels: { assistant: string; pages: (list: string) => string },
): string {
  const text = answer.content.trim();
  if (!text) return "";
  const pages = answer.pages?.length ? ` ${labels.pages(pageList(answer.pages))}` : "";
  return `${labels.assistant}: ${text}${pages}`;
}

/**
 * Enviar con Intro solo con teclado físico: con IME (japonés, chino…) Intro confirma la palabra, y en un móvil el
 * teclado de la pantalla no tiene Mayús + Intro, así que Intro tiene que poder hacer un salto de línea.
 */
export function enterSends(
  e: { key: string; shiftKey: boolean; isComposing: boolean },
  coarsePointer: boolean,
): boolean {
  return e.key === "Enter" && !e.shiftKey && !e.isComposing && !coarsePointer;
}
