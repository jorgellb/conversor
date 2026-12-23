// Botones que no se mueven mientras llega lo que tarda: si uno cambia de sitio entre pulsar y soltar, el clic va a parar a
// otro elemento y no hace nada (D-352). Se apunta por dónde pasan, fotograma a fotograma, en la página (lo que empuja algo
// que aparece) y en la ventana (lo que se desplaza sola).
import { expect, type Page } from "@playwright/test";

type Spots = Record<string, { page: string[]; window: string[] }>;

/** Antes de abrir la página. Cada elemento de `selector` se apunta con su `download` o, si no lo tiene, su texto. */
export async function watchSpots(page: Page, selector: string) {
  await page.addInitScript((sel: string) => {
    const seen: Spots = {};
    (window as unknown as { __spots: Spots }).__spots = seen;
    // Con decimales y medio píxel de margen: redondear antes de comparar da por movido lo que está a mitad de píxel. Se
    // compara con el último sitio apuntado, no con el fotograma anterior: así tampoco se escapa un movimiento lento.
    const note = (list: string[], x: number, y: number) => {
      const [lastX, lastY] = (list[list.length - 1] ?? "NaN,NaN").split(",").map(Number);
      if (!(Math.abs(x - lastX) <= 0.5 && Math.abs(y - lastY) <= 0.5)) list.push(`${x.toFixed(2)},${y.toFixed(2)}`);
    };
    const frame = () => {
      for (const el of document.querySelectorAll<HTMLElement>(sel)) {
        const box = el.getBoundingClientRect();
        const entry = (seen[el.getAttribute("download") ?? el.innerText] ??= { page: [], window: [] });
        note(entry.page, box.left + scrollX, box.top + scrollY);
        // Una vez visto, cuenta también cualquier desplazamiento de la ventana.
        if (entry.window.length || (box.bottom > 0 && box.top < innerHeight)) note(entry.window, box.left, box.top);
      }
      requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
  }, selector);
}

/** Cada uno de `names` ha estado en un solo sitio desde que se ve. */
export async function expectStill(page: Page, names: string[], label: string) {
  // Con la máquina cargada, un fotograma puede tardar: se espera a que pase uno por lo que hay ahora.
  const spots = await page.evaluate(async () => {
    for (let i = 0; i < 2; i++) await new Promise((next) => requestAnimationFrame(next));
    return (window as unknown as { __spots: Spots }).__spots;
  });
  for (const name of names) {
    expect(spots[name]?.page, `${label}: ${name}, en la página`).toHaveLength(1);
    expect(spots[name].window.slice(1), `${label}: ${name}, en la ventana`).toEqual([]);
  }
}

/** Ya no queda nada por llegar: ni código, ni descargas, ni un último repintado. */
export async function settled(page: Page) {
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(400);
}
