// crear-gif (D-472): las fotos salen en el orden de la lista, con su duración, y el GIF se ve en el resultado.
import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { frames, readGif } from "../../packages/client-tools/src/gif";
import { downloadFrom } from "./descargar";

test("dos fotos y un dibujo en un GIF, sin subirlos", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && r.method() !== "HEAD") sent.push(r.url());
  });
  await page.goto("/es/crear-gif");
  const files = await page.evaluate(() =>
    Promise.all(
      (["#c80000", "#00a000", "#0000c8"] as const).map(async (color, i) => {
        const canvas = document.createElement("canvas");
        [canvas.width, canvas.height] = i === 2 ? [300, 300] : [1200, 600];
        const ctx = canvas.getContext("2d")!;
        ctx.fillStyle = color;
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, i === 1 ? "image/jpeg" : "image/png", 1));
        return Array.from(new Uint8Array(await blob!.arrayBuffer()));
      }),
    ),
  );
  const input = page.locator('input[type="file"]').first();
  const item = (i: number, name: string) => ({ name, mimeType: "", buffer: Buffer.from(files[i]) });
  await input.setInputFiles([item(0, "a.png")]);
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("Elige al menos dos imágenes: el GIF pasa de una a otra.")).toBeVisible();

  await input.setInputFiles([item(1, "b.jpg"), item(2, "c.png")]);
  await page.getByLabel("Segundos por imagen").fill("0.4");
  await page.getByLabel("Tamaño (lado largo)").selectOption("320");
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("3 imágenes a 320 × 160 px; cada vuelta dura 1,2 s.")).toBeVisible();
  // Ni «97 % menos», que no es un ahorro, ni «Copiar imagen», que la pegaría quieta (D-473).
  await expect(page.getByText(/^Antes: .* Después: /)).toBeVisible();
  await expect(page.locator(".result-saving")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Copiar imagen/ })).toHaveCount(0);
  const file = await downloadFrom(page, page.getByRole("link", { name: /^Descargar/ }));
  expect(file.suggestedFilename()).toBe("animacion.gif");
  const bytes = new Uint8Array(readFileSync(await file.path()));
  const gif = readGif(bytes);
  // `frames` pinta siempre sobre los mismos píxeles: se leen según salen.
  const seen: number[][] = [];
  for (const f of frames(bytes, gif)) seen.push([f.pixels[80 * 320 + 160], f.pixels[80 * 320 + 10], f.delay]);
  expect([gif.width, gif.height, gif.loops]).toEqual([320, 160, 0]);
  const near = (color: number, [r, g, b]: number[]) =>
    [r, g, b].every((v, c) => Math.abs(((color >> (c * 8)) & 255) - v) <= 4);
  expect(seen.map(([, , delay]) => delay)).toEqual([40, 40, 40]);
  expect([near(seen[0][0], [200, 0, 0]), near(seen[1][0], [0, 160, 0]), near(seen[2][0], [0, 0, 200])]).toEqual([
    true,
    true,
    true,
  ]);
  // La cuadrada, entera y con márgenes blancos.
  expect(near(seen[2][1], [255, 255, 255])).toBe(true);
  expect(sent).toEqual([]);
});
