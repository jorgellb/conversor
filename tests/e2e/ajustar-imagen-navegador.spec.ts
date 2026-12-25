// ajustar-imagen (D-457): blanco y negro y niveles automáticos, con los píxeles que lee y escribe cada navegador.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { downloadFrom } from "./descargar";

const COLORS = ["#7a5a5a", "#5a7a5a", "#96a08c", "#8c96a0"];

/** Cuatro franjas de colores apagados, de 80 píxeles cada una. */
async function dull(page: Page): Promise<Buffer> {
  const data = await page.evaluate((colors) => {
    const canvas = document.createElement("canvas");
    canvas.width = 320;
    canvas.height = 200;
    const ctx = canvas.getContext("2d")!;
    colors.forEach((color, i) => {
      ctx.fillStyle = color;
      ctx.fillRect(i * 80, 0, 80, 200);
    });
    return canvas.toDataURL("image/png").split(",")[1];
  }, COLORS);
  return Buffer.from(data, "base64");
}

/** Medidas y color del centro de cada franja. */
async function read(page: Page, bytes: Buffer) {
  return page.evaluate(async (data) => {
    const raw = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    const bmp = await createImageBitmap(new Blob([raw]));
    const canvas = document.createElement("canvas");
    canvas.width = bmp.width;
    canvas.height = bmp.height;
    const ctx = canvas.getContext("2d")!;
    ctx.drawImage(bmp, 0, 0);
    const colors = [40, 120, 200, 280].map((x) => [...ctx.getImageData(x, 100, 1, 1).data].slice(0, 3));
    return { size: [bmp.width, bmp.height], colors };
  }, bytes.toString("base64"));
}

test("blanco y negro con niveles automáticos: grises, del negro al blanco, y sin cambios lo dice", async ({ page }) => {
  await page.goto("/es/ajustar-imagen");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: await dull(page) });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("Cambia algún ajuste para empezar.")).toBeVisible({ timeout: 30_000 });

  await page.getByLabel("Efecto", { exact: true }).selectOption({ label: "Blanco y negro" });
  await expect(page.getByLabel(/^Intensidad del color/)).toHaveCount(0);
  await page.getByLabel(/^Niveles automáticos/).check();
  // El deslizador y el número son el mismo valor (D-459).
  const contrast = page.locator('[data-option="contraste"]');
  await contrast.locator('input[type="range"]').fill("35");
  await expect(page.getByLabel(/^Contraste/)).toHaveValue("35");
  await page.getByLabel(/^Contraste/).fill("0");
  await expect(contrast.locator('input[type="range"]')).toHaveValue("0");
  await expect(page.locator("[data-live-preview]")).toHaveAttribute("data-live-preview", "ready", { timeout: 30_000 });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  const region = page.getByRole("region", { name: "Resultado" });
  const file = await downloadFrom(page, region.getByRole("link", { name: /foto-ajustada\.png/ }));
  const { size, colors } = await read(page, readFileSync(await file.path()));
  expect(size).toEqual([320, 200]);
  for (const [r, g, b] of colors) expect([g, b]).toEqual([r, r]);
  const tones = colors.map(([r]) => r);
  expect(Math.min(...tones)).toBeLessThan(35);
  expect(Math.max(...tones)).toBeGreaterThan(215);
});
