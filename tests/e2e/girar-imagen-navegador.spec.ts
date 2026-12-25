// girar-imagen (D-453): lo que enseña la página al pulsar los botones es lo que sale, píxel a píxel.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { insertExif } from "../../packages/client-tools/src/exif";
import { downloadFrom } from "./descargar";

/** Una foto de 400 × 300 en la que cada píxel dice dónde está. */
async function photo(page: Page, type = "image/png"): Promise<Buffer> {
  const data = await page.evaluate((mime) => {
    const canvas = document.createElement("canvas");
    canvas.width = 400;
    canvas.height = 300;
    const ctx = canvas.getContext("2d")!;
    const px = ctx.createImageData(400, 300);
    for (let i = 0; i < px.data.length; i += 4) {
      const n = i / 4;
      px.data.set([(n % 400) >> 1, Math.floor(n / 400) >> 1, 120, 255], i);
    }
    ctx.putImageData(px, 0, 0);
    return canvas.toDataURL(mime, 1).split(",")[1];
  }, type);
  return Buffer.from(data, "base64");
}

const POINTS: [number, number][] = [
  [0, 0],
  [120, 40],
  [299, 399],
];

/** Medidas y algunos colores de una imagen, leídos por el navegador. */
async function read(page: Page, bytes: Buffer) {
  return page.evaluate(
    async ([data, points]) => {
      const bytes = Uint8Array.from(atob(data as string), (c) => c.charCodeAt(0));
      const bmp = await createImageBitmap(new Blob([bytes]));
      const canvas = document.createElement("canvas");
      canvas.width = bmp.width;
      canvas.height = bmp.height;
      const ctx = canvas.getContext("2d")!;
      ctx.drawImage(bmp, 0, 0);
      const colors = (points as [number, number][]).map(([x, y]) => [...ctx.getImageData(x, y, 1, 1).data].slice(0, 2));
      return { size: [bmp.width, bmp.height], colors };
    },
    [bytes.toString("base64"), POINTS] as const,
  );
}

async function open(page: Page, file: { name: string; mimeType: string; buffer: Buffer }) {
  await page.goto("/es/girar-imagen");
  await page.locator('input[type="file"]').first().setInputFiles(file);
  await expect(page.locator("[data-turn-image]")).toBeVisible({ timeout: 15_000 });
}
const press = (page: Page, name: string) => page.getByRole("button", { name, exact: true }).click();

test("los botones giran lo que se ve, las opciones los siguen y el archivo sale igual que la vista previa", async ({
  page,
}) => {
  await page.goto("/es/girar-imagen");
  await open(page, { name: "foto.png", mimeType: "image/png", buffer: await photo(page) });
  await press(page, "Girar a la derecha");
  await expect(page.getByLabel("Giro", { exact: true })).toHaveValue("90");
  await press(page, "Voltear en horizontal");
  await expect(page.getByLabel("Voltear", { exact: true })).toHaveValue("horizontal");
  // Volteada, girar a la izquierda lo que se ve es girar a la derecha lo de dentro.
  await press(page, "Girar a la izquierda");
  await expect(page.getByLabel("Giro", { exact: true })).toHaveValue("180");
  await press(page, "Girar a la derecha");
  await expect(page.getByLabel("Giro", { exact: true })).toHaveValue("90");
  const shown = await page.locator("[data-turn-image]").evaluate(
    (c: HTMLCanvasElement, points) => ({
      size: [c.width, c.height],
      colors: points.map(([x, y]) => [...c.getContext("2d")!.getImageData(x, y, 1, 1).data].slice(0, 2)),
    }),
    POINTS,
  );
  await press(page, "Empezar");
  const region = page.getByRole("region", { name: "Resultado" });
  const file = await downloadFrom(page, region.getByRole("link", { name: /foto-girada\.png/ }));
  const got = await read(page, readFileSync(await file.path()));
  expect(got.size).toEqual([300, 400]);
  // Girada a la derecha y volteada: filas y columnas cambiadas.
  expect(got.colors).toEqual([
    [0, 0],
    [20, 60],
    [199, 149],
  ]);
  expect(shown).toEqual(got);
});

test("una foto de móvil con la nota de la cámara se ve derecha y sale con los píxeles colocados", async ({ page }) => {
  await page.goto("/es/girar-imagen");
  const tiff = Uint8Array.from([
    0x49, 0x49, 42, 0, 8, 0, 0, 0, 1, 0, 0x12, 1, 3, 0, 1, 0, 0, 0, 6, 0, 0, 0, 0, 0, 0, 0,
  ]);
  const buffer = Buffer.from(insertExif(new Uint8Array(await photo(page, "image/jpeg")), tiff));
  await open(page, { name: "movil.jpg", mimeType: "image/jpeg", buffer });
  await expect
    .poll(() => page.locator("[data-turn-image]").evaluate((c: HTMLCanvasElement) => [c.width, c.height]))
    .toEqual([300, 400]);
  await press(page, "Empezar");
  const region = page.getByRole("region", { name: "Resultado" });
  const file = await downloadFrom(page, region.getByRole("link", { name: /movil-girada\.jpg/ }));
  const bytes = readFileSync(await file.path());
  expect(bytes.includes("Exif")).toBe(false);
  expect((await read(page, bytes)).size).toEqual([300, 400]);
});

test("sin girar nada dice qué hacer", async ({ page }) => {
  await page.goto("/es/girar-imagen");
  await open(page, { name: "foto.png", mimeType: "image/png", buffer: await photo(page) });
  await press(page, "Empezar");
  await expect(page.getByText("Elige cómo girar o voltear la foto.")).toBeVisible({ timeout: 30_000 });
});
