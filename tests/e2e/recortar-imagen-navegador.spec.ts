// recortar-imagen (D-447): el recuadro se dibuja, se mueve y se estira sobre la foto, y sale justo ese trozo.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { insertExif } from "../../packages/client-tools/src/exif";
import { downloadFrom } from "./descargar";

/** Una foto de 800 × 600 en la que cada píxel dice dónde está: rojo, la columna entre cuatro; verde, la fila entre cuatro. */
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

/** Medidas y primer píxel del resultado, leídos por el propio navegador. */
async function read(page: Page, bytes: Buffer) {
  return page.evaluate(async (data) => {
    const blob = new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], { type: "image/png" });
    const bmp = await createImageBitmap(blob);
    const canvas = document.createElement("canvas");
    canvas.width = bmp.width;
    canvas.height = bmp.height;
    const ctx = canvas.getContext("2d")!;
    ctx.drawImage(bmp, 0, 0);
    return {
      width: bmp.width,
      height: bmp.height,
      first: [...ctx.getImageData(0, 0, 1, 1).data],
      last: [...ctx.getImageData(bmp.width - 1, bmp.height - 1, 1, 1).data],
    };
  }, bytes.toString("base64"));
}

async function open(page: Page) {
  await page.goto("/es/recortar-imagen");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: await photo(page) });
  const picker = page.locator("[data-crop-image]");
  await expect(page.getByText("Se conservan 800 × 600 px de 800 × 600.")).toBeVisible({ timeout: 15_000 });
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
  const field = (name: RegExp) => page.getByLabel(name).inputValue().then(Number);
  const region = async () => [
    await field(/^Desde la izquierda/),
    await field(/^Desde arriba/),
    await field(/^Ancho \(px/),
    await field(/^Alto \(px/),
  ];
  return { drag, region };
}

const near = (got: number[], want: number[]) =>
  got.forEach((n, i) => expect(Math.abs(n - want[i]), `${got} ≈ ${want}`).toBeLessThanOrEqual(4));

test("se dibuja, se mueve y se estira; las medidas pasan a sus campos y sale ese trozo", async ({ page }) => {
  const { drag, region } = await open(page);
  await drag([200, 150], [500, 350]);
  await expect(page.getByLabel(/^Ancho \(px/)).not.toHaveValue("0");
  near(await region(), [200, 150, 300, 200]);
  await drag([350, 250], [450, 300]); // desde el centro: se mueve
  near(await region(), [300, 200, 300, 200]);
  await drag([600, 300], [700, 320]); // el borde derecho: solo cambia el ancho
  near(await region(), [300, 200, 400, 200]);
  await drag([300, 200], [260, 160]); // la esquina de arriba a la izquierda
  near(await region(), [260, 160, 440, 240]);

  const [x, y, width, height] = await region();
  await expect(page.getByText(`Se conservan ${width} × ${height} px de 800 × 600.`)).toBeVisible();
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByRole("region", { name: "Resultado" })).toBeVisible({ timeout: 30_000 });
  const link = page.getByRole("link", { name: "foto-recortada.png" }).first();
  const out = await read(page, readFileSync(await (await downloadFrom(page, link)).path()));
  expect([out.width, out.height]).toEqual([width, height]);
  near(out.first, [x / 4, y / 4, 120, 255]);
});

test("con una proporción, el recuadro la guarda; sin elegir nada, dice qué falta", async ({ page }) => {
  const { drag } = await open(page);
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("Elige qué parte de la foto quieres conservar", { exact: false })).toBeVisible();

  await page.getByLabel("Proporción").selectOption({ label: "Cuadrada (1:1)" });
  await expect(page.getByText("Se conservan 600 × 600 px de 800 × 600.")).toBeVisible();
  await drag([102, 2], [300, 200]); // desde su esquina, hacia dentro
  await expect(page.getByLabel(/^Ancho \(px/)).not.toHaveValue("0");
  const width = Number(await page.getByLabel(/^Ancho \(px/).inputValue());
  expect(Math.abs(width - 400)).toBeLessThanOrEqual(4);
  await expect(page.getByText(`Se conservan ${width} × ${width} px de 800 × 600.`)).toBeVisible();
});

test("en un móvil la foto cabe y deja sitio para pasar la página", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 640 });
  await open(page);
  const box = (await page.locator("[data-crop-image]").boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(360);
  expect(box.height).toBeLessThanOrEqual(640 * 0.6 + 2);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(360);
});

test("una foto de móvil girada por su marca EXIF se recorta tal como se ve", async ({ page }) => {
  await page.goto("/es/recortar-imagen");
  // Tumbada en el archivo (800 × 600, la mitad de la izquierda roja) y con la marca de girarla a la derecha: se ve de pie, con
  // lo rojo arriba.
  const flat = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 800;
    canvas.height = 600;
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "#0000ff";
    ctx.fillRect(0, 0, 800, 600);
    ctx.fillStyle = "#ff0000";
    ctx.fillRect(0, 0, 400, 600);
    return canvas.toDataURL("image/jpeg", 0.95).split(",")[1];
  });
  // TIFF mínimo con una sola entrada: Orientation (0x0112) = 6.
  const tiff = [0x4d, 0x4d, 0, 42, 0, 0, 0, 8, 0, 1, 0x01, 0x12, 0, 3, 0, 0, 0, 1, 0, 6, 0, 0, 0, 0, 0, 0];
  const photo6 = Buffer.from(insertExif(Buffer.from(flat, "base64"), new Uint8Array(tiff)));
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "movil.jpg", mimeType: "image/jpeg", buffer: photo6 });
  await expect(page.getByText("Se conservan 600 × 800 px de 600 × 800.")).toBeVisible({ timeout: 15_000 });
  await page.getByLabel(/^Desde arriba/).fill("350");
  await page.getByLabel(/^Ancho \(px/).fill("120");
  await page.getByLabel(/^Alto \(px/).fill("100");
  await expect(page.getByText("Se conservan 120 × 100 px de 600 × 800.")).toBeVisible();
  await page.getByText("Opciones adicionales", { exact: true }).click();
  await page.getByLabel("Formato de salida").selectOption("png");
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  const link = page.getByRole("link", { name: "movil-recortada.png" }).first();
  const bytes = readFileSync(await (await downloadFrom(page, link)).path());
  const out = await read(page, bytes);
  expect([out.width, out.height]).toEqual([120, 100]);
  expect(out.first[0]).toBeGreaterThan(200); // la fila 350 aún es roja
  expect(out.last[2]).toBeGreaterThan(200); // y la 450, azul
});
