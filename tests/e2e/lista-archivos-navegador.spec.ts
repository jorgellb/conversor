// Los archivos elegidos (D-316): miniatura, páginas o medidas, y el orden que se quiera (arrastrando, con ↑ y ↓ o por
// nombre), que es el que llega a la herramienta.
import { readFileSync } from "node:fs";

import { PDFDocument, StandardFonts } from "@cantoo/pdf-lib";
import { expect, test, type Page } from "@playwright/test";

import { downloadFrom } from "./descargar";
import { JPG, PNG } from "./resultado-simulado";

async function pdf(pages: number, size: [number, number] = [400, 500]): Promise<Buffer> {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (let i = 1; i <= pages; i++) doc.addPage(size).drawText(`Pagina ${i}`, { x: 30, y: size[1] / 2, size: 24, font });
  return Buffer.from(await doc.save());
}

const asPdf = async (name: string, pages: number, size?: [number, number]) => ({
  name,
  mimeType: "application/pdf",
  buffer: await pdf(pages, size),
});
const names = (page: Page) => page.locator(".file-row-name").allTextContents();
const status = (page: Page, text: string) => page.getByRole("status").filter({ hasText: text });

/** Coge la fila por el asa y la suelta en la mitad de arriba (o de abajo) de otra, en pasos como una mano. */
async function dragRow(page: Page, from: string, onto: string, half: "top" | "bottom") {
  // El ratón solo coge lo que está en pantalla, y lejos de los bordes, donde la página se desplaza sola.
  await page.locator(".file-list").evaluate((el) => el.scrollIntoView({ block: "center", behavior: "instant" }));
  const handle = page.locator(".file-row", { hasText: from }).locator(".file-row-handle");
  const start = (await handle.boundingBox())!;
  const target = (await page.locator(".file-row", { hasText: onto }).boundingBox())!;
  await page.mouse.move(start.x + start.width / 2, start.y + start.height / 2);
  await page.mouse.down();
  await page.mouse.move(start.x + start.width / 2, target.y + target.height * (half === "top" ? 0.2 : 0.8), {
    steps: 15,
  });
  await page.mouse.up();
}

async function thumbsLoaded(page: Page, count: number) {
  const imgs = page.locator(".file-row-thumb img");
  await expect(imgs).toHaveCount(count, { timeout: 30_000 });
  for (const img of await imgs.all())
    await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth)).toBeGreaterThan(0);
}

test("cada PDF lleva su primera página en miniatura y cuántas tiene, y arriba el total", async ({ page }) => {
  await page.goto("/es/unir-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles([await asPdf("uno.pdf", 1), await asPdf("dos.pdf", 2), await asPdf("tres.pdf", 3)]);
  const rows = page.locator(".file-row");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("1 página");
  await expect(rows.nth(1)).toContainText("2 páginas");
  await expect(rows.nth(2)).toContainText("3 páginas");
  await thumbsLoaded(page, 3);
  await expect(page.getByText(/^3 archivos · \d/)).toBeVisible();
});

test("arrastrando el asa cambia el orden, y el PDF unido sale en ese orden", async ({ page }) => {
  await page.goto("/es/unir-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles([
      await asPdf("ancho.pdf", 1, [600, 300]),
      await asPdf("alto.pdf", 1, [300, 600]),
      await asPdf("cuadrado.pdf", 1, [400, 400]),
    ]);
  // Con las miniaturas puestas, las filas ya no cambian de alto.
  await thumbsLoaded(page, 3);
  await dragRow(page, "cuadrado.pdf", "ancho.pdf", "top");
  expect(await names(page)).toEqual(["cuadrado.pdf", "ancho.pdf", "alto.pdf"]);
  await expect(status(page, "cuadrado.pdf pasa al puesto 1 de 3.")).toBeAttached();
  await dragRow(page, "ancho.pdf", "alto.pdf", "bottom");
  expect(await names(page)).toEqual(["cuadrado.pdf", "alto.pdf", "ancho.pdf"]);
  // La fila soltada vuelve a su sitio sin desplazamiento.
  await expect(page.locator(".file-row", { hasText: "ancho.pdf" })).not.toHaveAttribute("style", /translate/);

  await page.getByRole("button", { name: "Empezar" }).click();
  const link = page.locator("a[download]").first();
  await expect(link).toBeVisible({ timeout: 60_000 });
  const download = await downloadFrom(page, link);
  const merged = await PDFDocument.load(readFileSync(await download.path()));
  expect(merged.getPages().map((p) => [p.getWidth(), p.getHeight()])).toEqual([
    [400, 400],
    [300, 600],
    [600, 300],
  ]);
});

test("con ↑ y ↓ el foco se queda en el mismo archivo y se dice el puesto nuevo", async ({ page }) => {
  await page.goto("/es/unir-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles([await asPdf("primero.pdf", 1), await asPdf("segundo.pdf", 1), await asPdf("tercero.pdf", 1)]);
  await page.getByRole("button", { name: "Bajar primero.pdf" }).focus();
  await page.keyboard.press("Enter");
  expect(await names(page)).toEqual(["segundo.pdf", "primero.pdf", "tercero.pdf"]);
  await expect(page.getByRole("button", { name: "Bajar primero.pdf" })).toBeFocused();
  await expect(status(page, "primero.pdf pasa al puesto 2 de 3.")).toBeAttached();
  await page.keyboard.press("Enter");
  expect(await names(page)).toEqual(["segundo.pdf", "tercero.pdf", "primero.pdf"]);
  // Ya es el último: «Bajar» se desactiva y el foco pasa a «Subir» del mismo archivo.
  await expect(page.getByRole("button", { name: "Subir primero.pdf" })).toBeFocused();
});

test("las imágenes dicen sus medidas, «Ordenar por nombre» entiende los números y «Quitar todos» vacía la lista", async ({
  page,
}) => {
  await page.goto("/es/imagenes-a-pdf");
  await page.locator('input[type="file"]').setInputFiles([
    { name: "foto 10.jpg", mimeType: "image/jpeg", buffer: JPG },
    { name: "foto 2.png", mimeType: "image/png", buffer: PNG },
    { name: "foto 1.jpg", mimeType: "image/jpeg", buffer: JPG },
  ]);
  const rows = page.locator(".file-row");
  await expect(rows.filter({ hasText: "foto 2.png" })).toContainText("8 × 8 px");
  await expect(rows.filter({ hasText: "foto 10.jpg" })).toContainText("12 × 8 px");
  await thumbsLoaded(page, 3);
  const sort = page.getByRole("button", { name: "Ordenar por nombre" });
  await sort.click();
  expect(await names(page)).toEqual(["foto 1.jpg", "foto 2.png", "foto 10.jpg"]);
  await expect(sort).toBeDisabled();
  await expect(status(page, "Ordenados por nombre.")).toBeAttached();
  await page.getByRole("button", { name: "Quitar todos" }).click();
  await expect(rows).toHaveCount(0);
  // Sin la lista, el foco vuelve a «Elegir archivos» (antes se quedaba en el <body>).
  await expect(page.locator("input[type=file][data-drop-anywhere]")).toBeFocused();
});

test("al quitar un archivo el foco pasa al ✕ del siguiente (o del anterior) y, con el último, a «Elegir archivos»", async ({
  page,
}) => {
  await page.goto("/es/unir-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles([await asPdf("a.pdf", 1), await asPdf("b.pdf", 1), await asPdf("c.pdf", 1)]);
  await page.getByRole("button", { name: "Quitar b.pdf" }).click();
  await expect(page.getByRole("button", { name: "Quitar c.pdf" })).toBeFocused();
  await expect(status(page, "b.pdf se ha quitado de la lista.")).toBeAttached();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Quitar a.pdf" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator(".file-row")).toHaveCount(0);
  await expect(page.locator("input[type=file][data-drop-anywhere]")).toBeFocused();
});

test("un PDF con contraseña lo dice antes de empezar, y uno solo no lleva asa ni flechas", async ({ page }) => {
  const doc = await PDFDocument.load(await pdf(2));
  doc.encrypt({ userPassword: "abrir", ownerPassword: "dueno" });
  await page.goto("/es/girar-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "cifrado.pdf", mimeType: "application/pdf", buffer: Buffer.from(await doc.save()) });
  const row = page.locator(".file-row");
  await expect(row).toContainText("Con contraseña", { timeout: 30_000 });
  await expect(row.locator(".file-row-handle")).toHaveCount(0);
  await expect(row.getByRole("button")).toHaveCount(1);
  await expect(row.getByRole("button", { name: "Quitar cifrado.pdf" })).toBeVisible();
});

test("en una herramienta del servidor el PDF no carga el motor para la miniatura", async ({ page }) => {
  const engine: string[] = [];
  page.on("request", (r) => {
    if (/pdfium|\.wasm/i.test(r.url())) engine.push(r.url());
  });
  await page.goto("/es/comprimir-pdf");
  await page.locator('input[type="file"]').setInputFiles([await asPdf("grande.pdf", 2)]);
  const thumb = page.locator(".file-row-thumb");
  await expect(thumb).toHaveText("PDF");
  await page.waitForLoadState("networkidle");
  await expect(thumb.locator("img")).toHaveCount(0);
  await expect(page.locator(".file-row")).not.toContainText("páginas");
  expect(engine).toEqual([]);
});
