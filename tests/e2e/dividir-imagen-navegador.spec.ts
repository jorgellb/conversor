// dividir-imagen (D-462): los cortes que se ven sobre la foto son los que salen, y las partes llevan cada una lo suyo.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";
import { unzipSync } from "fflate";

import { downloadFrom } from "./descargar";

const [W, H] = [400, 300];

/** Una foto en la que cada píxel dice dónde está. */
async function photo(page: Page): Promise<Buffer> {
  const data = await page.evaluate(
    ([width, height]) => {
      const canvas = document.createElement("canvas");
      Object.assign(canvas, { width, height });
      const ctx = canvas.getContext("2d")!;
      const px = ctx.createImageData(width, height);
      for (let i = 0; i < px.data.length; i += 4) {
        const n = i / 4;
        px.data.set([(n % width) >> 1, Math.floor(n / width) >> 1, 120, 255], i);
      }
      ctx.putImageData(px, 0, 0);
      return canvas.toDataURL("image/png").split(",")[1];
    },
    [W, H],
  );
  return Buffer.from(data, "base64");
}

/** Medidas y color de la primera esquina de una imagen, leídos por el navegador. */
async function read(page: Page, bytes: Uint8Array) {
  return page.evaluate(async (data) => {
    const bmp = await createImageBitmap(new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))]));
    const canvas = document.createElement("canvas");
    Object.assign(canvas, { width: bmp.width, height: bmp.height });
    const ctx = canvas.getContext("2d")!;
    ctx.drawImage(bmp, 0, 0);
    return { size: [bmp.width, bmp.height], corner: [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 2) };
  }, Buffer.from(bytes).toString("base64"));
}

test("los cortes se ven sobre la foto, siguen a las opciones y las partes salen por ahí", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && r.method() !== "HEAD") sent.push(r.url());
  });
  await page.goto("/es/dividir-imagen");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: await photo(page) });
  const lines = page.locator("[data-split-lines] .split-image-light");
  await expect(lines).toHaveAttribute("d", /^M0 0V300M133 0V300M267 0V300M400 0V300M0 0H400M0 100H400/);
  await expect(page.getByText("9 partes de 133 × 100 px")).toBeVisible();
  // El dibujo ocupa lo mismo que la foto: si no, los cortes no irían por donde se ven.
  const [image, drawn] = await Promise.all([
    page.locator(".split-image > img").boundingBox(),
    page.locator("[data-split-lines]").boundingBox(),
  ]);
  for (const side of ["x", "y", "width", "height"] as const)
    expect(Math.abs(image![side] - drawn![side]), side).toBeLessThanOrEqual(1);

  await page.getByLabel("Filas").fill("1");
  await page.getByLabel("Forma de cada parte").selectOption("1:1");
  await expect(page.getByText("3 partes de 133 × 133 px")).toBeVisible();
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  // «Descargar todo» va lo primero, y no debajo de todas las vistas previas (D-463).
  const names = page.locator(".result-file a");
  await expect(names).toHaveCount(4);
  await expect(names.first()).toHaveAccessibleName("Descargar todo · foto-partes.zip");
  await expect(names.nth(1)).toHaveAccessibleName("Descargar · foto-1.png");
  const second = page.getByRole("link", { name: /foto-2\.png/ });
  const file = await downloadFrom(page, second);
  expect(file.suggestedFilename()).toBe("foto-2.png");
  // Centrada: 399 de 400 de ancho y de la fila 83 a la 216.
  expect(await read(page, readFileSync(await file.path()))).toEqual({ size: [133, 133], corner: [133 >> 1, 83 >> 1] });
  expect(sent).toEqual([]);
});

test("en trozos de una medida van en un ZIP, y si no se divide lo dice", async ({ page }) => {
  await page.goto("/es/dividir-imagen");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "sprites.png", mimeType: "image/png", buffer: await photo(page) });
  await page.getByLabel("Cómo dividirla").selectOption("medida");
  await page.getByLabel("Ancho de cada trozo (px)").fill("500");
  await page.getByLabel("Alto de cada trozo (px)").fill("500");
  const start = page.getByRole("button", { name: "Empezar", exact: true });
  await start.click();
  await expect(page.getByText(/^Con estas opciones la imagen sale entera/)).toBeVisible();
  await page.getByLabel("Ancho de cada trozo (px)").fill("100");
  await page.getByLabel("Alto de cada trozo (px)").fill("64");
  await expect(page.getByText("20 partes de 100 × 64 px")).toBeVisible();
  await start.click();
  const zip = await downloadFrom(page, page.getByRole("link", { name: /sprites-partes\.zip|^Descargar/ }).first());
  const parts = unzipSync(readFileSync(await zip.path()));
  expect(Object.keys(parts)).toHaveLength(20);
  expect(await read(page, parts["sprites-2-3.png"])).toEqual({ size: [100, 64], corner: [100, 32] });
  expect((await read(page, parts["sprites-5-1.png"])).size).toEqual([100, 44]);
});
