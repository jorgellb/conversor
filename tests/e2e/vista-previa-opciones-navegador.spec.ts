// Vista previa en vivo de las opciones (D-318): la página como saldrá, junto a las opciones, rehecha al cambiarlas y sin
// enviar nada.
import { randomBytes } from "node:crypto";
import { readFileSync } from "node:fs";

import { PDFDocument, rgb } from "@cantoo/pdf-lib";
import { expect, test, type Locator, type Page } from "@playwright/test";

import { downloadFrom } from "./descargar";
import { expectStill, settled, watchSpots } from "./quieto";
import { PNG } from "./resultado-simulado";

/** Páginas con un recuadro gris claro en medio (no cuenta como tinta) y, si se pide, un adjunto que no se comprime. */
async function blank(pages: number, extraBytes = 0): Promise<Buffer> {
  const doc = await PDFDocument.create();
  for (let i = 0; i < pages; i++)
    doc.addPage([400, 500]).drawRectangle({ x: 100, y: 200, width: 200, height: 100, color: rgb(0.92, 0.92, 0.92) });
  if (extraBytes) await doc.attach(randomBytes(extraBytes), "relleno.bin", { mimeType: "application/octet-stream" });
  return Buffer.from(await doc.save({ useObjectStreams: false }));
}

/** Píxeles con tinta en el tercio de arriba, el del medio y el de abajo de la página pintada. */
function inkByBand(canvas: Locator): Promise<number[]> {
  return canvas.evaluate((c: HTMLCanvasElement) => {
    const { data, width, height } = c.getContext("2d")!.getImageData(0, 0, c.width, c.height);
    const bands = [0, 0, 0];
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++)
        if (data[(y * width + x) * 4] < 200) bands[Math.min(2, Math.floor((3 * y) / height))]++;
    }
    return bands;
  });
}

/** Lo que se envía con cuerpo: una herramienta del navegador no envía nada, tampoco para la vista previa. */
function watchUploads(page: Page): string[] {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && r.method() !== "HEAD") sent.push(`${r.method()} ${r.url()}`);
  });
  return sent;
}

const ready = (preview: Locator) => expect(preview).toHaveAttribute("data-live-preview", "ready", { timeout: 30_000 });

test("«Empezar» no se mueve mientras llega la vista previa, en escritorio y en el móvil", async ({ page }) => {
  // Antes la vista previa aparecía al llegar su código y crecía con la página y la fila «1 de 3»: con pocas opciones
  // empujaba «Empezar» unos 250 px entre el mousedown y el mouseup de un clic, que se perdía.
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/es/numerar-paginas-pdf");
    await page
      .locator('input[type="file"]')
      .setInputFiles({ name: "informe.pdf", mimeType: "application/pdf", buffer: await blank(3) });
    const start = page.getByRole("button", { name: "Empezar", exact: true });
    await expect(start).toBeEnabled();
    await expect(page.locator(".live-preview")).toBeAttached();
    const top = async () => Math.round((await start.boundingBox())!.y);
    const before = await top();
    await ready(page.locator("[data-live-preview]"));
    await expect(page.locator("[data-live-preview]")).toContainText("1 de 3");
    expect(await top(), `${width} px`).toBe(before);
  }
});

test("«Empezar» tampoco se mueve con un PDF con contraseña o que pesa demasiado", async ({ page }) => {
  // Con contraseña, el recuadro desaparecía al saberlo; si pesaba demasiado, al llegar el código: todo lo de debajo subía.
  const doc = await PDFDocument.create();
  doc.addPage([400, 500]);
  doc.encrypt({ userPassword: "abrir", ownerPassword: "dueno" });
  const cases = [
    { name: "cerrado.pdf", buffer: Buffer.from(await doc.save()), text: "El PDF tiene contraseña: te la pediremos" },
    {
      name: "grande.pdf",
      buffer: await blank(1, 11 * 1024 * 1024),
      text: "Sin vista previa: el archivo pesa más de 10 MB.",
    },
  ];
  await watchSpots(page, "button:enabled");
  for (const width of [1280, 390])
    for (const { name, buffer, text } of cases) {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/es/numerar-paginas-pdf");
      await page.locator('input[type="file"]').setInputFiles({ name, mimeType: "application/pdf", buffer });
      await expect(page.getByText(text)).toBeVisible();
      await settled(page);
      await expect(page.getByText(text)).toBeVisible();
      await expectStill(page, ["Empezar"], `${name}, ${width} px`);
    }
});

test("con contraseña, la vista previa sale en su sitio al escribirla", async ({ page }) => {
  const doc = await PDFDocument.create();
  doc.addPage([400, 500]);
  doc.encrypt({ userPassword: "abrir", ownerPassword: "dueno" });
  await page.goto("/es/numerar-paginas-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "cerrado.pdf", mimeType: "application/pdf", buffer: Buffer.from(await doc.save()) });
  await expect(page.locator("[data-live-preview]")).toHaveAttribute("data-live-preview", "locked", { timeout: 30_000 });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await page.getByLabel("Contraseña de cerrado.pdf").fill("abrir");
  await page.locator("form").getByRole("button", { name: "Empezar" }).click();
  await ready(page.locator("[data-live-preview]"));
});

test("numerar páginas: el número sale donde dice «Posición», se mueve al cambiarla y se pasa de página", async ({
  page,
}) => {
  const sent = watchUploads(page);
  await page.goto("/es/numerar-paginas-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "informe.pdf", mimeType: "application/pdf", buffer: await blank(3) });
  const preview = page.locator("[data-live-preview]");
  await ready(preview);
  await expect(preview.getByRole("img", { name: "Página 1 con estas opciones" })).toBeVisible();
  await expect(preview).toContainText("1 de 3");
  const canvas = preview.locator('canvas[data-rendered="1"]');
  // Abajo, al centro (lo de serie): tinta abajo y nada arriba.
  await expect
    .poll(async () => {
      const [top, , bottom] = await inkByBand(canvas);
      return top === 0 && bottom > 0;
    })
    .toBe(true);
  await page.getByLabel("Posición", { exact: true }).selectOption("arriba-derecha");
  await expect
    .poll(
      async () => {
        const [top, , bottom] = await inkByBand(canvas);
        return top > 0 && bottom === 0;
      },
      { timeout: 30_000 },
    )
    .toBe(true);
  await ready(preview);
  await preview.getByRole("button", { name: "Página siguiente" }).click();
  await expect(preview).toContainText("2 de 3");
  await expect(preview.getByRole("img", { name: "Página 2 con estas opciones" })).toBeVisible();
  expect(sent).toEqual([]);
});

test("varias páginas por hoja: con 4 por hoja, las 4 páginas caben en una sola", async ({ page }) => {
  await page.goto("/es/varias-paginas-por-hoja");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "apuntes.pdf", mimeType: "application/pdf", buffer: await blank(4) });
  const preview = page.locator("[data-live-preview]");
  await ready(preview);
  await expect(preview).toContainText("1 de 2");
  await page.getByLabel("Páginas por hoja").selectOption("4");
  await expect(preview.locator(".live-preview-nav")).toHaveCount(0, { timeout: 30_000 });
  await ready(preview);
});

test("marca de agua: sin la imagen que piden las opciones lo dice, y con ella vuelve a salir", async ({ page }) => {
  await page.goto("/es/marca-de-agua-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "contrato.pdf", mimeType: "application/pdf", buffer: await blank(1) });
  const preview = page.locator("[data-live-preview]");
  await ready(preview);
  await page.getByLabel("Tipo").selectOption("imagen");
  await expect(preview).toHaveAttribute("data-live-preview", "failed", { timeout: 30_000 });
  await expect(preview).toContainText("Con estas opciones no hay vista previa: revisa si falta alguna.");
  await page.locator('input[type="file"]').setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: PNG });
  await ready(preview);
  await expect(preview).toContainText("Así quedará con estas opciones.");
});

test("póster en varias hojas: cuántas salen se ve al elegirlas, con un PDF y con una foto (D-461)", async ({
  page,
}) => {
  const sent = watchUploads(page);
  await page.goto("/es/poster-en-varias-hojas");
  const input = page.locator('input[type="file"]');
  await input.setInputFiles({ name: "cartel.pdf", mimeType: "application/pdf", buffer: await blank(1) });
  const preview = page.locator("[data-live-preview]");
  await ready(preview);
  await expect(preview).toContainText("1 de 4");
  await page.getByLabel("Hojas de ancho").fill("3");
  await expect(preview).toContainText("1 de 9", { timeout: 30_000 });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  const link = page.getByRole("link", { name: /^Descargar/ });
  await expect(page.getByText("El póster mide 55 × 68,8 cm: 3 hojas de ancho por 3 de alto.")).toBeVisible();
  const file = await downloadFrom(page, link);
  expect(file.suggestedFilename()).toBe("cartel-poster.pdf");
  expect((await PDFDocument.load(readFileSync(await file.path()))).getPageCount()).toBe(9);

  await page.goto("/es/poster-en-varias-hojas");
  await input.setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: PNG });
  await ready(preview);
  await page.getByLabel("Tamaño del póster").selectOption("ancho");
  await page.getByLabel("Ancho del póster (cm)").fill("1000");
  await expect(preview).toHaveAttribute("data-live-preview", "failed", { timeout: 30_000 });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText(/^Saldrían [\d.]+ hojas y el máximo es 300\./)).toBeVisible();
  expect(sent).toEqual([]);
});

test("con un PDF de más de 10 MB no se rehace en cada cambio: lo dice", async ({ page }) => {
  await page.goto("/es/cambiar-tamano-pagina-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "grande.pdf", mimeType: "application/pdf", buffer: await blank(1, 11 * 1024 * 1024) });
  await expect(page.getByText("Sin vista previa: el archivo pesa más de 10 MB.")).toBeVisible();
  await expect(page.locator("[data-live-preview]")).toHaveCount(0);
});

test("en inglés, y en una herramienta sin vista previa no sale", async ({ page }) => {
  await page.goto("/en/split-pages-in-half");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "scan.pdf", mimeType: "application/pdf", buffer: await blank(2) });
  const preview = page.locator("[data-live-preview]");
  await ready(preview);
  await expect(preview).toContainText("This is how it will look with these options.");
  await expect(preview.getByRole("img", { name: "Page 1 with these options" })).toBeVisible();
  await page.goto("/es/girar-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "scan.pdf", mimeType: "application/pdf", buffer: await blank(2) });
  await expect(page.locator(".file-row")).toHaveCount(1);
  await page.waitForLoadState("networkidle");
  await expect(page.locator("[data-live-preview]")).toHaveCount(0);
});
