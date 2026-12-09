import { PDFDocument, StandardFonts } from "@cantoo/pdf-lib";
import { expect, test, type Page } from "@playwright/test";

// Vistas propias en un móvil de 360 px: nada se sale por la derecha y las barras caben en una fila. Antes, en
// escribir-pdf la barra ocupaba seis filas y la hoja A4 (794 px) obligaba a deslizar cada línea; en lector-pdf la barra
// ocupaba cinco filas y el panel lateral dejaba la página en 120 px; en marcadores-pdf, comparar-pdf y buscar-en-pdf la
// página (360, 380 y 420 px) se salía de la pantalla; y en hacer-pdf-rellenable las propiedades del campo quedaban
// debajo de todas las páginas.

test.use({ viewport: { width: 360, height: 740 }, isMobile: true, hasTouch: true, serviceWorkers: "block" });

async function textPdf(pages: string[][]): Promise<Buffer> {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (const lines of pages) {
    const p = doc.addPage([595, 842]);
    lines.forEach((t, i) => p.drawText(t, { x: 50, y: 780 - i * 24, size: 14, font }));
  }
  return Buffer.from(await doc.save());
}

const pdf = async (name: string, pages: string[][]) => ({
  name,
  mimeType: "application/pdf",
  buffer: await textPdf(pages),
});

/** El documento no se desliza en horizontal: lo ancho se desliza dentro de su propio contenedor. */
async function expectNoOverflow(page: Page, label: string) {
  const { scroll, client } = await page.evaluate(() => ({
    scroll: document.documentElement.scrollWidth,
    client: document.documentElement.clientWidth,
  }));
  expect(scroll, label).toBeLessThanOrEqual(client);
}

async function rightEdge(page: Page, selector: string): Promise<number> {
  const box = await page.locator(selector).first().boundingBox();
  return box ? box.x + box.width : Number.POSITIVE_INFINITY;
}

test("escribir-pdf en el móvil: barra en una fila y hoja al ancho de la pantalla", async ({ page }) => {
  await page.goto("/es/escribir-pdf");
  await expect(page.locator("[data-escribir-editor]")).toBeVisible({ timeout: 30_000 });
  await page.locator('[data-plantilla="informe"]').click();
  await expectNoOverflow(page, "escribir-pdf");
  const bar = page.getByRole("toolbar", { name: "Formato del texto" });
  expect((await bar.boundingBox())!.height).toBeLessThan(80);
  expect(await rightEdge(page, ".escribir-hoja")).toBeLessThanOrEqual(360);
  await expect(page.getByText("Ajustada al ancho de la pantalla", { exact: false })).toBeVisible();

  // «Ver como página» deja la hoja a su tamaño real; se desliza dentro de su marco, no la página entera.
  const pageView = page.getByRole("button", { name: "Ver como página" });
  await pageView.click();
  await expect(pageView).toHaveAttribute("aria-pressed", "true");
  expect((await page.locator(".escribir-hoja").boundingBox())!.width).toBeGreaterThan(700);
  await expectNoOverflow(page, "escribir-pdf como página");
});

test("lector-pdf en el móvil: barra en una fila y panel encima de las páginas", async ({ page }) => {
  await page.goto("/es/lector-pdf");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles(await pdf("libro.pdf", [["Uno"], ["Dos"], ["Tres"]]));
  const bar = page.getByRole("toolbar", { name: "Herramientas del lector" });
  await expect(bar).toBeVisible({ timeout: 30_000 });
  expect((await bar.boundingBox())!.height).toBeLessThan(80);
  await expectNoOverflow(page, "lector-pdf");
  await page.getByRole("button", { name: "Panel lateral" }).click();
  const panel = page.getByRole("complementary", { name: "Panel lateral" });
  await expect(panel).toBeVisible();
  expect((await panel.boundingBox())!.width).toBeGreaterThan(300);
  await expectNoOverflow(page, "lector-pdf con panel");
});

test("marcadores-pdf en el móvil: la página cabe en la pantalla", async ({ page }) => {
  await page.goto("/es/marcadores-pdf");
  await page.locator('input[type="file"]').setInputFiles(await pdf("libro.pdf", [["Uno"], ["Dos"]]));
  await expect(page.getByText("Este PDF no tiene marcadores.")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('canvas[data-rendered="1"]')).toHaveCount(1, { timeout: 30_000 });
  await expectNoOverflow(page, "marcadores-pdf");
  expect(await rightEdge(page, 'canvas[data-rendered="1"]')).toBeLessThanOrEqual(360);
});

test("comparar-pdf en el móvil: superposición y deslizador caben en la pantalla", async ({ page }) => {
  await page.goto("/es/comparar-pdf");
  await page.getByLabel("Archivo A (original)").setInputFiles(await pdf("a.pdf", [["El precio es 100 euros"]]));
  await page.getByLabel("Archivo B (nuevo)").setInputFiles(await pdf("b.pdf", [["El precio es 120 euros"]]));
  await expect(page.getByRole("complementary", { name: "Cambios" })).toContainText("1 cambio", { timeout: 30_000 });
  await page.getByRole("tab", { name: "Superposición" }).click();
  await expect(page.locator('canvas[data-overlay][data-rendered="1"]')).toHaveCount(1, { timeout: 30_000 });
  await expectNoOverflow(page, "comparar-pdf superposición");
  await page.getByRole("tab", { name: "Deslizador" }).click();
  await expect(page.locator("[data-slider-b]")).toHaveCount(1);
  await expectNoOverflow(page, "comparar-pdf deslizador");
});

test("buscar-en-pdf en el móvil: la página resaltada cabe en la pantalla", async ({ page }) => {
  await page.goto("/es/buscar-en-pdf");
  await page.locator('input[type="file"]').setInputFiles([await pdf("contrato.pdf", [["Contrato de alquiler"]])]);
  await page.getByLabel("Texto a buscar").fill("contrato");
  await page.getByRole("button", { name: "Buscar", exact: true }).click();
  const results = page.getByRole("region", { name: "Resultados" });
  await expect(results).toContainText("1 resultado", { timeout: 30_000 });
  await results.locator("[data-result]").first().click();
  const hit = page.getByRole("dialog").locator("[data-hit]");
  await expect(hit).toHaveCount(1, { timeout: 30_000 });
  await expectNoOverflow(page, "buscar-en-pdf");
  expect(await rightEdge(page, "[role=dialog] [data-hit]")).toBeLessThanOrEqual(360);
});

test("hacer-pdf-rellenable en el móvil: las propiedades del campo elegido se ven sin bajar", async ({ page }) => {
  await page.goto("/es/hacer-pdf-rellenable");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles(await pdf("solicitud.pdf", [["Nombre:"], ["Firma:"]]));
  const sheet = page.locator("svg.touch-none[viewBox]").first();
  await expect(sheet).toBeVisible({ timeout: 30_000 });
  await page.getByRole("toolbar").first().getByRole("button", { name: "Texto", exact: true }).click();
  await sheet.scrollIntoViewIfNeeded();
  await sheet.tap({ position: { x: 100, y: 120 } });
  const props = page.getByRole("complementary", { name: "Propiedades del campo" });
  await expect(props.getByLabel("Nombre", { exact: true })).toBeVisible();
  const box = (await props.boundingBox())!;
  expect(box.y).toBeLessThan(740);
  expect(box.y + box.height).toBeLessThanOrEqual(741);
  await expectNoOverflow(page, "hacer-pdf-rellenable");
});
