import { PDFDocument, StandardFonts } from "@cantoo/pdf-lib";
import { expect, test, type Locator, type Page } from "@playwright/test";

import { waitHydrated } from "./hidratado";

// Editores sobre lienzo sin ratón (WCAG 2.1.1 y 2.5.7) y con el dedo: editar-pdf, el diseñador de formularios y
// montar-pdf. Lo que se anuncia va en la región `role="status"` oculta de cada editor.

const said = (page: Page) => page.locator("[data-canvas-status]");

/** Toca el centro de un elemento con coordenadas, como un dedo (`tap()` desplazaría la página hasta la barra pegada). */
async function tapCenter(page: Page, target: Locator) {
  const box = (await target.boundingBox())!;
  await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
}

async function blankEditor(page: Page, slug: string) {
  await page.goto(`/es/${slug}`);
  await waitHydrated(page, "main button");
  const start = page.getByRole("button", { name: "Empezar con una página en blanco" });
  await start.click();
  await expect(page.locator("svg[data-lienzo]").first()).toBeVisible();
}

test.describe("editar-pdf con el teclado", () => {
  test("colocar, mover, cambiar el tamaño, quitar la selección, deshacer y borrar", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 1600 });
    await blankEditor(page, "editar-pdf");

    // Un botón de herramienta pulsado con Intro pone el objeto en el centro de la página, con el foco.
    await page.getByRole("button", { name: "Rectángulo", exact: true }).press("Enter");
    const rect = page.getByRole("button", { name: "Rectángulo, página 1" });
    await expect(rect).toBeFocused();
    await expect(rect).toHaveAttribute("aria-pressed", "true");
    await expect(said(page)).toContainText("Nuevo objeto en el centro de la página 1");
    const shape = rect.locator("rect").first();
    const x0 = Number(await shape.getAttribute("x"));

    await page.keyboard.press("Shift+ArrowRight");
    await page.keyboard.press("ArrowRight");
    expect(Number(await shape.getAttribute("x"))).toBeCloseTo(x0 + 11, 3);
    await expect(said(page)).toHaveText(/^Posición \d+, \d+ pt$/);

    await page.keyboard.press("Alt+ArrowRight");
    await expect(shape).toHaveAttribute("width", "161");
    await expect(said(page)).toHaveText("Tamaño 161 × 80 pt");
    await page.keyboard.press("Control+z");
    await expect(shape).toHaveAttribute("width", "160");

    await rect.focus();
    await page.keyboard.press("Escape");
    await expect(rect).toHaveAttribute("aria-pressed", "false");
    await expect(said(page)).toHaveText("Sin selección");

    // Un texto se abre para escribir; Intro lo vuelve a abrir.
    await page.getByRole("button", { name: "Texto", exact: true }).press("Enter");
    await expect(page.getByRole("textbox", { name: "Texto" })).toBeFocused();
    await page.keyboard.type("Hola");
    await page.keyboard.press("Tab");
    const text = page.getByRole("button", { name: "Texto «Hola», página 1" });
    await text.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("textbox", { name: "Texto" })).toBeFocused();
    await page.keyboard.press("Escape");

    // Supr borra y el foco pasa al objeto siguiente de la página.
    await rect.focus();
    await page.keyboard.press("Delete");
    await expect(rect).toHaveCount(0);
    await expect(said(page)).toHaveText("Se ha borrado: Rectángulo");
    await expect(text).toBeFocused();
  });

  test("el polígono se termina con Intro o pulsando otra vez el primer vértice", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 1600 });
    await blankEditor(page, "editar-pdf");
    await page.getByRole("button", { name: "Polígono", exact: true }).click();
    await expect(page.getByText(/^Haz clic en cada vértice/)).toBeVisible();
    const close = page.getByRole("button", { name: "Cerrar el polígono" });
    await expect(close).toBeDisabled();
    const sheet = page.locator("svg[data-lienzo]").first();
    const click = async (fx: number, fy: number) => {
      const box = (await sheet.boundingBox())!;
      await page.mouse.click(box.x + box.width * fx, box.y + box.height * fy);
    };
    for (const [fx, fy] of [
      [0.2, 0.3],
      [0.4, 0.3],
      [0.3, 0.45],
    ])
      await click(fx, fy);
    await expect(close).toBeEnabled();
    await page.keyboard.press("Enter");
    const polygons = page.getByRole("button", { name: "Polígono, página 1" });
    await expect(polygons).toHaveCount(1);
    await expect(said(page)).toHaveText("Polígono cerrado.");

    for (const [fx, fy] of [
      [0.2, 0.6],
      [0.4, 0.6],
      [0.3, 0.75],
      [0.2, 0.6],
    ])
      await click(fx, fy);
    await expect(polygons).toHaveCount(2);
    await expect(polygons.nth(1).locator("polygon")).toHaveAttribute("points", /^(\S+ ){2}\S+$/); // tres vértices

    // Escape cancela uno a medias.
    await click(0.6, 0.6);
    await click(0.8, 0.6);
    await page.keyboard.press("Escape");
    await expect(polygons).toHaveCount(2);
  });
});

test.describe("editar-pdf con el dedo", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });

  test("el polígono se cierra con «Cerrar el polígono» o tocando el primer vértice, con la ayuda táctil", async ({
    page,
  }) => {
    await blankEditor(page, "editar-pdf");
    await page.getByRole("button", { name: "Polígono", exact: true }).tap();
    await expect(page.getByText(/^Toca cada vértice/)).toBeVisible();
    await expect(page.getByText(/^Haz clic en cada vértice/)).toBeHidden();
    const sheet = page.locator("svg[data-lienzo]").first();
    await sheet.scrollIntoViewIfNeeded();
    const tap = async (fx: number, fy: number) => {
      const box = (await sheet.boundingBox())!;
      await page.touchscreen.tap(box.x + box.width * fx, box.y + box.height * fy);
    };
    for (const [fx, fy] of [
      [0.2, 0.3],
      [0.6, 0.3],
      [0.4, 0.5],
    ])
      await tap(fx, fy);
    const close = page.getByRole("button", { name: "Cerrar el polígono" });
    await expect(close).toBeEnabled();
    await tapCenter(page, close);
    const polygons = page.getByRole("button", { name: "Polígono, página 1" });
    await expect(polygons).toHaveCount(1);

    for (const [fx, fy] of [
      [0.2, 0.6],
      [0.5, 0.6],
      [0.35, 0.75],
      [0.2, 0.6],
    ])
      await tap(fx, fy);
    await expect(polygons).toHaveCount(2);
  });

  test("fuera de los objetos el dedo desplaza la página; sobre un objeto lo arrastra; «Editar el texto»", async ({
    page,
    context,
  }) => {
    await blankEditor(page, "editar-pdf");
    const sheet = page.locator("svg[data-lienzo]").first();
    await page.getByRole("button", { name: "Rectángulo", exact: true }).tap();
    await sheet.scrollIntoViewIfNeeded();
    const at = async (fx: number, fy: number): Promise<[number, number]> => {
      const box = (await sheet.boundingBox())!;
      return [box.x + box.width * fx, box.y + box.height * fy];
    };
    // Gestos de un dedo con CDP: Playwright solo da toques sueltos.
    const cdp = await context.newCDPSession(page);
    const swipe = async ([x0, y0]: [number, number], [x1, y1]: [number, number]) => {
      await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: x0, y: y0 }] });
      for (let i = 1; i <= 10; i += 1)
        await cdp.send("Input.dispatchTouchEvent", {
          type: "touchMove",
          touchPoints: [{ x: x0 + ((x1 - x0) * i) / 10, y: y0 + ((y1 - y0) * i) / 10 }],
        });
      // El dedo se para antes de levantarse. Sin la pausa, Chromium ve un barrido muy rápido, lanza la inercia y el
      // toque siguiente solo la frena: no llega el clic y la herramienta no cambia.
      await page.waitForTimeout(150);
      await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    };
    await swipe(await at(0.2, 0.1), await at(0.5, 0.2)); // dibuja el rectángulo
    await page.getByRole("button", { name: "Seleccionar y mover" }).tap();
    const rect = page.getByRole("button", { name: "Rectángulo, página 1" });
    await expect(rect).toHaveAttribute("aria-pressed", "true");

    // Arrastrar el rectángulo lo mueve y la página no se desplaza.
    const before = (await rect.boundingBox())!;
    const scrollBefore = await page.evaluate(() => window.scrollY);
    const center: [number, number] = [before.x + before.width / 2, before.y + before.height / 2];
    await swipe(center, [center[0] + 40, center[1] + 60]);
    await expect.poll(async () => Math.round((await rect.boundingBox())!.x - before.x)).toBe(40);
    expect(await page.evaluate(() => window.scrollY)).toBe(scrollBefore);

    // El asa se coge con el dedo (zona de 32 px) y cambia el tamaño.
    const handle = page.locator('rect[data-handle="resize"]');
    const zone = (await handle.boundingBox())!;
    expect(Math.round(zone.width)).toBeGreaterThanOrEqual(32);
    const width = (await rect.boundingBox())!.width;
    await swipe([zone.x + zone.width - 4, zone.y + zone.height - 4], [zone.x + zone.width + 26, zone.y + zone.height]);
    await expect.poll(async () => Math.round((await rect.boundingBox())!.width - width)).toBeGreaterThan(20);

    // Desplazar en un hueco baja la página y no suelta la selección; un toque en un hueco, sí.
    await page.evaluate(() => window.scrollTo(0, 0));
    await sheet.scrollIntoViewIfNeeded();
    const y0 = await page.evaluate(() => window.scrollY);
    const empty = await at(0.85, 0.9);
    await swipe(empty, [empty[0], empty[1] - 200]);
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(y0);
    await expect(rect).toHaveAttribute("aria-pressed", "true");
    await page.touchscreen.tap(...(await at(0.9, 0.97)));
    await expect(rect).toHaveAttribute("aria-pressed", "false");

    // Sin doble clic en el dedo: «Editar el texto» en la barra.
    await page.evaluate(() => window.scrollTo(0, 0));
    await sheet.scrollIntoViewIfNeeded();
    await page.getByRole("button", { name: "Texto", exact: true }).tap();
    await page.touchscreen.tap(...(await at(0.3, 0.45)));
    await page.keyboard.type("Hola");
    await page.getByRole("button", { name: "Seleccionar y mover" }).tap();
    const text = page.getByRole("button", { name: "Texto «Hola», página 1" });
    const box = (await text.boundingBox())!;
    await page.touchscreen.tap(box.x + 5, box.y + box.height / 2);
    await tapCenter(page, page.getByRole("button", { name: "Editar el texto" }));
    await expect(page.getByRole("textbox", { name: "Texto" })).toHaveValue("Hola");
  });
});

test.describe("crear-formulario-pdf", () => {
  async function place(page: Page, kind: string, fx: number, fy: number) {
    await page.getByRole("button", { name: kind, exact: true }).click();
    const sheet = page.getByLabel("Página 1");
    const box = (await sheet.boundingBox())!;
    await sheet.click({ position: { x: box.width * fx, y: box.height * fy } });
  }

  test("con el teclado: Escape, varios con Mayúsculas + Intro y moverlos juntos", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 1600 });
    await blankEditor(page, "crear-formulario-pdf");
    await place(page, "Texto", 0.2, 0.2);
    await place(page, "Casilla", 0.2, 0.4);
    const texto = page.getByRole("button", { name: "Texto: Texto 1" });
    const casilla = page.getByRole("button", { name: "Casilla: Casilla 1" });
    const several = page.getByRole("button", { name: "Elegir varios" });

    await texto.focus();
    await expect(texto).toHaveAttribute("aria-pressed", "true");
    await page.keyboard.press("Escape");
    await expect(texto).toHaveAttribute("aria-pressed", "false");
    await expect(said(page)).toHaveText("Sin selección");

    await page.keyboard.press("Shift+Enter");
    await expect(several).toHaveAttribute("aria-pressed", "true");
    await expect(said(page)).toHaveText("1 campo elegido");
    await casilla.focus(); // con «Elegir varios», Tab no suelta la selección
    await expect(texto).toHaveAttribute("aria-pressed", "true");
    await page.keyboard.press("Enter");
    await expect(casilla).toHaveAttribute("aria-pressed", "true");
    await expect(said(page)).toHaveText("2 campos elegidos");
    // «Alinear» va con las propiedades, no encima de las páginas (allí bajaba la hoja al elegir el segundo).
    await expect(
      page.getByRole("complementary", { name: "Propiedades del campo" }).getByRole("group", { name: "Alinear" }),
    ).toBeVisible();

    const tx = (await texto.boundingBox())!.x;
    const cx = (await casilla.boundingBox())!.x;
    await page.keyboard.press("Shift+ArrowRight");
    await expect.poll(async () => Math.round((await texto.boundingBox())!.x - tx)).toBeGreaterThan(0);
    expect(Math.round((await casilla.boundingBox())!.x - cx)).toBe(Math.round((await texto.boundingBox())!.x - tx));
    await expect(said(page)).toHaveText(/^Posición \d+, \d+ · \d+ × \d+ pt$/);

    await page.keyboard.press("Escape");
    await expect(several).toHaveAttribute("aria-pressed", "false");
    await expect(casilla).toHaveAttribute("aria-pressed", "false");

    await texto.focus();
    await page.keyboard.press("Delete");
    await expect(texto).toHaveCount(0);
    await expect(casilla).toBeFocused();
    await expect(page.getByText("1 campo", { exact: true })).toBeVisible();
  });

  test.describe("con el dedo", () => {
    test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });

    test("«Elegir varios» añade y quita campos con cada toque, sin mover la hoja bajo el dedo", async ({ page }) => {
      await blankEditor(page, "crear-formulario-pdf");
      const sheet = page.locator("svg[data-lienzo]").first();
      // Los dos en lo alto de la hoja: con un campo elegido, las propiedades se pegan abajo y tapan hasta media pantalla.
      for (const [kind, fx] of [
        ["Texto", 0.15],
        ["Casilla", 0.7],
      ] as const) {
        await sheet.scrollIntoViewIfNeeded();
        const box = (await sheet.boundingBox())!;
        // Ni elegir el tipo de campo ni colocarlo mueven la hoja: su ayuda ocupa el hueco de la ayuda general. (Con
        // `tap()`, Playwright desplazaría la página para llegar a la barra pegada arriba.)
        await tapCenter(page, page.getByRole("button", { name: kind, exact: true }));
        expect((await sheet.boundingBox())!.y).toBe(box.y);
        await page.touchscreen.tap(box.x + box.width * fx, box.y + box.height * 0.08);
        await expect(page.getByRole("button", { name: kind, exact: true })).toHaveAttribute("aria-pressed", "false");
        expect((await sheet.boundingBox())!.y).toBe(box.y);
      }
      const texto = page.getByRole("button", { name: "Texto: Texto 1" });
      const casilla = page.getByRole("button", { name: "Casilla: Casilla 1" });
      await expect(casilla).toHaveAttribute("aria-pressed", "true");
      await expect(page.getByText(/^En pantalla táctil: elige un tipo de campo/)).toBeVisible();
      await page.getByRole("button", { name: "Elegir varios" }).tap();

      // Con el segundo campo elegido sale «Alinear», en las propiedades pegadas abajo: el primero no se mueve de su
      // sitio en la pantalla. Antes la barra aparecía encima de las páginas y la hoja bajaba unos 140 px, a menudo
      // hasta debajo de las propiedades.
      const shape = texto.locator("rect").first();
      const where = async () => {
        const box = (await casilla.boundingBox())!;
        return [Math.round(box.x), Math.round(box.y)];
      };
      const before = await where();
      await tapCenter(page, shape);
      await expect(texto).toHaveAttribute("aria-pressed", "true");
      await expect(casilla).toHaveAttribute("aria-pressed", "true");
      const props = page.getByRole("complementary", { name: "Propiedades del campo" });
      await expect(props.getByRole("group", { name: "Alinear" })).toBeVisible();
      expect(await where()).toEqual(before);

      // Otro toque lo quita, y tampoco se mueve nada.
      await tapCenter(page, shape);
      await expect(texto).toHaveAttribute("aria-pressed", "false");
      await expect(casilla).toHaveAttribute("aria-pressed", "true");
      await expect(props.getByRole("group", { name: "Alinear" })).toHaveCount(0);
      expect(await where()).toEqual(before);
    });

    test("un campo colocado donde se pegan las propiedades sube a la vista", async ({ page }) => {
      await blankEditor(page, "crear-formulario-pdf");
      const sheet = page.locator("svg[data-lienzo]").first();
      await page.getByRole("button", { name: "Texto", exact: true }).tap();
      // La parte de abajo de la hoja, al pie de la pantalla.
      await sheet.evaluate((el) => el.scrollIntoView({ block: "end", behavior: "instant" }));
      const box = (await sheet.boundingBox())!;
      await page.touchscreen.tap(box.x + box.width * 0.3, Math.min(box.y + box.height * 0.9, 780));
      const field = page.getByRole("button", { name: "Texto: Texto 1" });
      await expect(field).toHaveAttribute("aria-pressed", "true");
      // Las propiedades se pegan abajo y la página sube lo justo para que el campo, con su asa, quede encima.
      const props = page.getByRole("complementary", { name: "Propiedades del campo" });
      await expect
        .poll(async () => {
          const f = (await field.boundingBox())!;
          return f.y + f.height <= (await props.boundingBox())!.y;
        })
        .toBe(true);
      expect((await field.boundingBox())!.y).toBeGreaterThan(0);
    });
  });
});

test("montar-pdf: los botones nombran la página y el foco la sigue al subirla", async ({ page }) => {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (const text of ["A", "B", "C"]) doc.addPage([300, 400]).drawText(text, { x: 40, y: 300, size: 40, font });
  await page.goto("/es/montar-pdf");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "uno.pdf", mimeType: "application/pdf", buffer: Buffer.from(await doc.save()) });
  const column = page.locator('[data-column="uno"]');
  await expect(column.locator("[data-card]")).toHaveCount(3, { timeout: 30_000 });

  const up = page.getByRole("button", { name: "Subir uno.pdf · 3" });
  await up.focus();
  await page.keyboard.press("Enter");
  await expect(said(page)).toHaveText("uno.pdf · 3 pasa al puesto 2 de 3.");
  await expect(up).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(said(page)).toHaveText("uno.pdf · 3 pasa al puesto 1 de 3.");
  // Arriba del todo «Subir» se desactiva y el foco pasa a «Bajar» de la misma página.
  await expect(up).toBeDisabled();
  await expect(page.getByRole("button", { name: "Bajar uno.pdf · 3" })).toBeFocused();
  await expect(column.locator("[data-card]").first()).toHaveAttribute("data-card", "uno.pdf#3");

  await page.getByRole("button", { name: "Borrar uno.pdf · 3" }).click();
  await expect(said(page)).toHaveText("Se ha borrado uno.pdf · 3.");
  await expect(page.getByRole("button", { name: "Borrar uno.pdf · 1" })).toBeFocused();
});
