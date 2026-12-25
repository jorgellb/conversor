// censurar-imagen (D-449): las zonas se dibujan sobre la foto, con ratón, dedo o teclado, y lo tapado no queda en el archivo.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { downloadFrom } from "./descargar";

/** Una foto de 800 × 600 en la que cada píxel dice dónde está. */
async function photo(page: Page): Promise<Buffer> {
  const data = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 800;
    canvas.height = 600;
    const ctx = canvas.getContext("2d")!;
    const px = ctx.createImageData(800, 600);
    for (let i = 0; i < px.data.length; i += 4) {
      const n = i / 4;
      px.data.set([(n % 800) / 4, Math.floor(n / 800) / 4, 120, 255], i);
    }
    ctx.putImageData(px, 0, 0);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  return Buffer.from(data, "base64");
}

/** Colores de algunos puntos del resultado, leídos por el propio navegador. */
async function colors(page: Page, bytes: Buffer, points: [number, number][]) {
  return page.evaluate(
    async ([data, at]) => {
      const blob = new Blob([Uint8Array.from(atob(data as string), (c) => c.charCodeAt(0))], { type: "image/png" });
      const bmp = await createImageBitmap(blob);
      const canvas = document.createElement("canvas");
      canvas.width = bmp.width;
      canvas.height = bmp.height;
      const ctx = canvas.getContext("2d")!;
      ctx.drawImage(bmp, 0, 0);
      return (at as [number, number][]).map(([x, y]) => [...ctx.getImageData(x, y, 1, 1).data].slice(0, 3));
    },
    [bytes.toString("base64"), points] as const,
  );
}

async function open(page: Page) {
  await page.goto("/es/censurar-imagen");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: await photo(page) });
  await expect(page.getByText("Todavía no has tapado nada.")).toBeVisible({ timeout: 15_000 });
  const picker = page.locator("[data-zones-image]");
  /** Arrastra de un punto a otro, en píxeles de la foto. */
  const drag = async (from: [number, number], to: [number, number]) => {
    await picker.scrollIntoViewIfNeeded();
    const box = (await picker.boundingBox())!;
    const k = box.width / 800;
    await page.mouse.move(box.x + from[0] * k, box.y + from[1] * k);
    await page.mouse.down();
    await page.mouse.move(box.x + ((from[0] + to[0]) / 2) * k, box.y + ((from[1] + to[1]) / 2) * k);
    await page.mouse.move(box.x + to[0] * k, box.y + to[1] * k);
    await page.mouse.up();
  };
  /** Las zonas escritas en las opciones, como números. */
  const zones = async () =>
    (await page.getByLabel(/^Zonas en píxeles/).inputValue())
      .split("\n")
      .filter(Boolean)
      .map((l) => l.split(", ").map(Number));
  return { picker, drag, zones };
}

const near = (got: number[], want: number[], by = 4) =>
  got.forEach((n, i) => expect(Math.abs(n - want[i]), `${got} ≠ ${want}`).toBeLessThanOrEqual(by));

test("varias zonas: se dibujan, se mueven, se estiran y se quitan; el archivo sale tapado y sin subir nada", async ({
  page,
}) => {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (!["GET", "HEAD"].includes(r.method()) && !r.url().includes("/api/auth/")) sent.push(r.url());
  });
  const { drag, zones } = await open(page);
  await page.getByText("Opciones adicionales", { exact: true }).click();
  await drag([100, 100], [300, 200]);
  await drag([500, 300], [600, 500]);
  await expect(page.getByText("2 zonas tapadas.")).toBeVisible();
  near((await zones())[0], [100, 100, 200, 100]);
  near((await zones())[1], [500, 300, 100, 200]);
  // La primera se coge por el centro; la segunda, ya marcada, por una esquina.
  await drag([200, 150], [250, 170]);
  near((await zones())[0], [150, 120, 200, 100]);
  await drag([550, 400], [550, 400]);
  await drag([600, 500], [700, 560]);
  near((await zones())[1], [500, 300, 200, 260]);
  // La vista previa ya está tapada.
  const shown = await page
    .locator("[data-zones-image] canvas")
    .evaluate((c: HTMLCanvasElement) => [...c.getContext("2d")!.getImageData(250, 170, 1, 1).data]);
  expect(shown).toEqual([0, 0, 0, 255]);
  // Una tercera, que se borra con el teclado sin tener que buscarla.
  await drag([20, 400], [90, 500]);
  await expect(page.getByText("3 zonas tapadas.")).toBeVisible();
  await page.keyboard.press("Delete");
  await expect(page.getByText("2 zonas tapadas.")).toBeVisible();

  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  const region = page.getByRole("region", { name: "Resultado" });
  await expect(region.getByText("Se han tapado 2 zonas.")).toBeVisible({ timeout: 30_000 });
  const bytes = readFileSync(
    await (await downloadFrom(page, region.getByRole("link", { name: /foto-censurada\.png/ }))).path(),
  );
  const got = await colors(page, bytes, [
    [250, 170],
    [600, 430],
    [50, 450],
    [400, 40],
  ]);
  expect(got).toEqual([
    [0, 0, 0],
    [0, 0, 0],
    [12, 112, 120],
    [100, 10, 120],
  ]);
  expect(sent).toEqual([]);
});

test("solo con el teclado: añadir, mover, cambiar de tamaño, pixelar y quitar", async ({ page }) => {
  const { zones } = await open(page);
  await page.getByText("Opciones adicionales", { exact: true }).click();
  const start = page.getByRole("button", { name: "Empezar", exact: true });
  await page.getByRole("button", { name: "Añadir zona" }).press("Enter");
  await expect(page.getByRole("button", { name: "Zona 1: 200 × 75 px" })).toBeFocused();
  expect(await zones()).toEqual([[300, 75, 200, 75]]);
  for (const key of ["ArrowLeft", "ArrowDown", "ArrowDown", "Shift+ArrowRight", "Shift+ArrowUp"])
    await page.keyboard.press(key);
  expect(await zones()).toEqual([[292, 91, 208, 67]]);
  await page.getByLabel("Cómo taparlo").selectOption("pixelar");
  await expect(page.getByLabel("Color", { exact: true })).toHaveCount(0);
  await start.click();
  const region = page.getByRole("region", { name: "Resultado" });
  await expect(region.getByText("lo más seguro es taparlos con un color")).toBeVisible({ timeout: 30_000 });
  const bytes = readFileSync(
    await (await downloadFrom(page, region.getByRole("link", { name: /foto-censurada\.png/ }))).path(),
  );
  // Dentro de un mismo cuadro (26 × 22 píxeles), un solo color.
  const [a, b, c] = await colors(page, bytes, [
    [293, 92],
    [316, 112],
    [320, 112],
  ]);
  expect(a).toEqual(b);
  expect(a).not.toEqual(c);
});

test("sin marcar nada dice qué hacer, y con otra foto se empieza de cero", async ({ page }) => {
  const { drag } = await open(page);
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("Arrastra sobre la foto para marcar qué tapar")).toBeVisible({ timeout: 30_000 });
  await drag([100, 100], [300, 200]);
  await expect(page.getByText("1 zona tapada.")).toBeVisible();
  await page.getByRole("button", { name: /^Quitar foto\.png/ }).click();
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "otra.png", mimeType: "image/png", buffer: await photo(page) });
  await expect(page.getByText("Todavía no has tapado nada.")).toBeVisible();
  // Y en otra visita, el estilo se recuerda; las zonas, no.
  await drag([100, 100], [300, 200]);
  await page.getByLabel("Cómo taparlo").selectOption("difuminar");
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByRole("region", { name: "Resultado" })).toBeVisible({ timeout: 30_000 });
  await open(page);
  await expect(page.getByLabel("Cómo taparlo")).toHaveValue("difuminar");
});
