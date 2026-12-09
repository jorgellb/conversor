import { PDFDocument } from "@cantoo/pdf-lib";
import { expect, test } from "@playwright/test";

// D-333 y D-334: los valores iniciales de las opciones siguen el idioma de la página, sin cambiar el registro ni la API.

test("en inglés el OCR empieza en inglés; en español, en español", async ({ page }) => {
  await page.goto("/en/ocr-pdf");
  await expect(page.getByLabel("Languages")).toHaveValue("eng");
  await page.goto("/es/ocr-pdf");
  await expect(page.getByLabel("Idiomas")).toHaveValue("spa");
});

test("split-pdf en inglés empieza con «{name}-{n}» y nombra las partes con el archivo", async ({ page }) => {
  const doc = await PDFDocument.create();
  doc.addPage([200, 200]);
  doc.addPage([200, 200]);
  await page.goto("/en/split-pdf");
  await expect(page.getByLabel("Output name pattern")).toHaveValue("{name}-{n}");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "informe.pdf", mimeType: "application/pdf", buffer: Buffer.from(await doc.save()) });
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.locator('a[download="informe-1.pdf"]')).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('a[download="informe-2.pdf"]')).toBeVisible();
});
