import { expect, test, type Page } from "@playwright/test";
import { PDFDocument } from "@cantoo/pdf-lib";

import { waitHydrated } from "./hidratado";

// D-296: un archivo soltado fuera del recuadro ya no hace que el navegador lo abra en la pestaña (se perdía la página con
// lo que tuviera a medias). En una herramienta entra como si se hubiera soltado dentro, también antes de hidratar; en un
// editor, que no tiene dónde añadirlo sin cambiar lo abierto, no se puede soltar.

// Lo que atiende el service worker no pasa por `page.route` (la prueba de antes de hidratar retiene el JavaScript).
test.use({ serviceWorkers: "block" });

async function pdf(): Promise<number[]> {
  const doc = await PDFDocument.create();
  doc.addPage([200, 200]);
  return Array.from(await doc.save());
}

/** Arrastra y suelta archivos sobre un elemento; devuelve si la página atendió cada evento (si no, el navegador abre el archivo). */
function dropOn(
  page: Page,
  selector: string,
  files: { name: string; bytes: number[] }[],
): Promise<Record<string, boolean>> {
  return page.evaluate(
    ({ selector, files }) => {
      const data = new DataTransfer();
      for (const f of files) data.items.add(new File([new Uint8Array(f.bytes)], f.name, { type: "application/pdf" }));
      const handled: Record<string, boolean> = {};
      for (const type of ["dragover", "drop"]) {
        const event = new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer: data });
        document.querySelector(selector)!.dispatchEvent(event);
        handled[type] = event.defaultPrevented;
      }
      return handled;
    },
    { selector, files },
  );
}

test("una herramienta recibe los archivos soltados fuera del recuadro", async ({ page }) => {
  await page.goto("/es/unir-pdf");
  await waitHydrated(page, "main input[type=file]");
  const bytes = await pdf();
  expect(
    await dropOn(page, "h1", [
      { name: "uno.pdf", bytes },
      { name: "dos.pdf", bytes },
    ]),
  ).toEqual({ dragover: true, drop: true });
  const main = page.locator("main");
  await expect(main.getByText("uno.pdf", { exact: true })).toBeVisible();
  await expect(main.getByText("dos.pdf", { exact: true })).toBeVisible();
  // Dentro del recuadro sigue como siempre, y una sola vez.
  expect(await dropOn(page, "main .dropzone", [{ name: "tres.pdf", bytes }])).toEqual({ dragover: true, drop: true });
  await expect(main.getByText("tres.pdf", { exact: true })).toHaveCount(1);
});

test("soltado antes de hidratar, el archivo espera a que la herramienta esté lista", async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(/\/_next\/static\/chunks\/.+\.js(\?.*)?$/, async (route) => {
    await gate;
    await route.continue();
  });
  await page.goto("/es/unir-pdf", { waitUntil: "domcontentloaded" });
  expect(await dropOn(page, "h1", [{ name: "pronto.pdf", bytes: await pdf() }])).toEqual({
    dragover: true,
    drop: true,
  });
  release();
  await expect(page.locator("main").getByText("pronto.pdf", { exact: true })).toBeVisible();
});

test("soltado mientras React hidrata, cuando ya escucha pero le falta el código de la herramienta (D-471)", async ({
  page,
}) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(/\/_next\/static\/chunks\/.+\.js(\?.*)?$/, async (route) => {
    const response = await route.fetch();
    if ((await response.text()).includes("data-drop-anywhere")) await gate;
    await route.fulfill({ response });
  });
  await page.goto("/es/unir-pdf", { waitUntil: "commit" });
  await page.waitForFunction(() => Object.keys(document).some((k) => k.startsWith("_reactListening")));
  const input = page.locator("input[data-drop-anywhere]");
  expect(await input.evaluate((el) => Object.keys(el).some((k) => k.startsWith("__reactProps")))).toBe(false);
  expect(await dropOn(page, "main .dropzone", [{ name: "a-medias.pdf", bytes: await pdf() }])).toEqual({
    dragover: true,
    drop: true,
  });
  release();
  await expect(page.locator("main").getByText("a-medias.pdf", { exact: true })).toHaveCount(1);
  // Puede quedar código llegando (el de las páginas enlazadas) cuando la prueba termina.
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("en un editor el navegador no abre el archivo soltado fuera del recuadro", async ({ page }) => {
  await page.goto("/es/marcadores-pdf");
  await waitHydrated(page, "main input[type=file]");
  expect(await dropOn(page, "h1", [{ name: "otro.pdf", bytes: await pdf() }])).toEqual({ dragover: true, drop: true });
  // No tiene dónde añadirlo: sigue esperando su PDF.
  await expect(page.locator("main canvas")).toHaveCount(0);
  await expect(page).toHaveURL(/\/es\/marcadores-pdf$/);
});
