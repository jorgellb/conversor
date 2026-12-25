import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

// leer-codigo-qr con una foto borrosa (D-448). Se prueba en los tres motores porque cada uno agranda las fotos a su manera, y
// de eso depende la segunda pasada.

/** Barras de un UPC-A (con su dígito de control), de ancho 1 y con sus márgenes. */
function upcA(digits: string): string {
  const L = [
    "0001101",
    "0011001",
    "0010011",
    "0111101",
    "0100011",
    "0110001",
    "0101111",
    "0111011",
    "0110111",
    "0001011",
  ];
  const half = (part: string, dark: boolean) =>
    [...part].map((d) => (dark ? L[+d].replace(/./g, (b) => (b === "1" ? "0" : "1")) : L[+d])).join("");
  const quiet = "0".repeat(15);
  return `${quiet}101${half(digits.slice(0, 6), false)}01010${half(digits.slice(6), true)}101${quiet}`;
}

test("una foto borrosa de un código de producto se lee, con las cifras impresas y un CSV para Excel", async ({
  page,
}) => {
  await page.goto("/es/leer-codigo-qr");
  // Barras de 4 píxeles, desenfocadas 2 píxeles a cada lado: la primera pasada no las lee en ningún motor.
  const photo = await page.evaluate((bits) => {
    const [bar, soft, height] = [4, 2, 160];
    const line = Array.from({ length: bits.length * bar }, (_, x) => (bits[Math.floor(x / bar)] === "1" ? 40 : 215));
    const canvas = document.createElement("canvas");
    canvas.width = line.length;
    canvas.height = height;
    const g = canvas.getContext("2d")!;
    line.forEach((_, x) => {
      const near = line.slice(Math.max(0, x - soft), x + soft + 1);
      const v = Math.round(near.reduce((a, b) => a + b, 0) / near.length);
      g.fillStyle = `rgb(${v} ${v} ${v})`;
      g.fillRect(x, 0, 1, height);
    });
    return canvas.toDataURL("image/png").split(",")[1];
  }, upcA("027011006951"));
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "producto.png", mimeType: "image/png", buffer: Buffer.from(photo, "base64") });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.locator("code").first()).toHaveText("027011006951", { timeout: 30_000 });
  await expect(page.getByText("producto.png: 1 código (texto).")).toBeVisible();
  const [csv] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: /codigos-leidos\.csv/ }).click(),
  ]);
  expect(readFileSync(await csv.path(), "utf-8")).toContain("producto.png;1;UPC-A;027011006951");
});
