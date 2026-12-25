// marca-de-agua-imagen (D-456): el texto con letras de verdad y el logo, en la vista previa y en el archivo.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { downloadFrom } from "./descargar";

/** Un PNG liso; con `hole`, con el centro de otro color y el resto transparente (un logo). */
async function picture(page: Page, width: number, height: number, color: string, hole = false): Promise<Buffer> {
  const data = await page.evaluate(
    ([w, h, fill, logo]) => {
      const canvas = document.createElement("canvas");
      canvas.width = w as number;
      canvas.height = h as number;
      const ctx = canvas.getContext("2d")!;
      ctx.fillStyle = fill as string;
      if (logo) ctx.fillRect(canvas.width / 4, canvas.height / 4, canvas.width / 2, canvas.height / 2);
      else ctx.fillRect(0, 0, canvas.width, canvas.height);
      return canvas.toDataURL("image/png").split(",")[1];
    },
    [width, height, color, hole] as const,
  );
  return Buffer.from(data, "base64");
}

/** Medidas de la imagen y recuadro de lo que no es del color de la esquina de arriba. */
async function marked(page: Page, bytes: Buffer) {
  return page.evaluate(async (data) => {
    const raw = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    const bmp = await createImageBitmap(new Blob([raw]));
    const canvas = document.createElement("canvas");
    canvas.width = bmp.width;
    canvas.height = bmp.height;
    const ctx = canvas.getContext("2d")!;
    ctx.drawImage(bmp, 0, 0);
    const px = ctx.getImageData(0, 0, bmp.width, bmp.height).data;
    let [left, top, right, bottom, n] = [bmp.width, bmp.height, 0, 0, 0];
    const seen = new Set<string>();
    for (let y = 0; y < bmp.height; y += 1)
      for (let x = 0; x < bmp.width; x += 1) {
        const i = (y * bmp.width + x) * 4;
        if (Math.abs(px[i] - px[0]) + Math.abs(px[i + 1] - px[1]) + Math.abs(px[i + 2] - px[2]) < 12) continue;
        n += 1;
        seen.add([...px.slice(i, i + 3)].join());
        left = Math.min(left, x);
        right = Math.max(right, x + 1);
        top = Math.min(top, y);
        bottom = Math.max(bottom, y + 1);
      }
    return { size: [bmp.width, bmp.height], box: { left, top, right, bottom }, n, seen: [...seen].slice(0, 5000) };
  }, bytes.toString("base64"));
}

const choose = (page: Page, file: { name: string; mimeType: string; buffer: Buffer }) =>
  page.locator('input[type="file"]').first().setInputFiles(file);
const ready = (page: Page) =>
  expect(page.locator("[data-live-preview]")).toHaveAttribute("data-live-preview", "ready", { timeout: 30_000 });
async function result(page: Page, name: RegExp) {
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  const region = page.getByRole("region", { name: "Resultado" });
  const file = await downloadFrom(page, region.getByRole("link", { name }));
  return marked(page, readFileSync(await file.path()));
}

test("un texto con tildes sale en su esquina, al tamaño pedido y con contorno", async ({ page }) => {
  await page.goto("/es/marca-de-agua-imagen");
  await choose(page, { name: "foto.png", mimeType: "image/png", buffer: await picture(page, 900, 600, "#4a7a50") });
  await page.getByLabel("Texto", { exact: true }).fill("© Peñón Ágil 😀");
  await page.getByLabel(/^Opacidad/).fill("1");
  await ready(page);
  // Se empieza viendo el resultado entero: la marca puede estar en cualquier lado.
  await expect(page.locator(".live-image-range")).toHaveValue("0");
  await expect(page.locator(".live-image-tag")).toHaveText(["Después"]);
  const got = await result(page, /foto-marca\.png/);
  expect(got.size).toEqual([900, 600]);
  // El 30 % del ancho, a un 3 % (18 píxeles) de los bordes.
  expect(Math.abs(got.box.right - 882)).toBeLessThanOrEqual(3);
  expect(Math.abs(got.box.bottom - 582)).toBeLessThanOrEqual(3);
  expect(Math.abs(got.box.right - got.box.left - 270)).toBeLessThanOrEqual(6);
  // Letras blancas, contorno negro y el amarillo del emoji.
  const near = (want: number[]) =>
    got.seen.some((c) => c.split(",").every((v, i) => Math.abs(Number(v) - want[i]) <= 12));
  expect(near([255, 255, 255])).toBe(true);
  expect(near([0, 0, 0])).toBe(true);
  expect(
    got.seen.some((c) =>
      c
        .split(",")
        .map(Number)
        .every((v, i) => (i < 2 ? v > 150 : v < 110)),
    ),
  ).toBe(true);
});

test("el logo se elige aparte, y sin él se dice", async ({ page }) => {
  await page.goto("/es/marca-de-agua-imagen");
  const logo = await picture(page, 200, 200, "#d02020", true);
  await choose(page, { name: "foto.png", mimeType: "image/png", buffer: await picture(page, 900, 600, "#4a7a50") });
  await page.getByLabel("Marca", { exact: true }).selectOption({ label: "Logo" });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("Elige el archivo de tu logo.")).toBeVisible({ timeout: 30_000 });
  await page
    .locator('.file-field input[type="file"]')
    .setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: logo });
  await expect(page.locator(".file-field-name")).toHaveText("logo.png");
  await page.getByLabel(/^Opacidad/).fill("1");
  await ready(page);
  const got = await result(page, /foto-marca\.png/);
  // El logo mide 180 × 180 (30 % del alto); lo pintado es su mitad de dentro.
  const { left, top, right, bottom } = got.box;
  for (const [value, want] of [
    [left, 747],
    [top, 447],
    [right, 837],
    [bottom, 537],
  ])
    expect(Math.abs(value - want)).toBeLessThanOrEqual(2);
});
