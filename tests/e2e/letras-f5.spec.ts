import { readFileSync, writeFileSync } from "node:fs";

import { PDFDict, PDFDocument, PDFName, type PDFStream } from "@cantoo/pdf-lib";
import { expect, test, type Page } from "@playwright/test";

import { createPdfiumRenderer, type PdfiumModule } from "../../packages/client-tools/src/pdfium";

import { downloadFrom } from "./descargar";
import { waitHydrated } from "./hidratado";

// Lo que se escribe con letras que las Noto no tienen (D-412): emojis, «✓», chino, árabe… En la pantalla se veía bien y en el
// archivo salían cuadraditos vacíos. Aquí se busca el texto en el PDF y el color de los emojis en lo que se ve.

/** Un cuadrado gris de 30 × 30. */
const PHOTO =
  "iVBORw0KGgoAAAANSUhEUgAAAB4AAAAeCAYAAAA7MK6iAAAAK0lEQVR4nO3NMQEAAAgDoGlyo1vBzwcKUJlMHvRHKhaLxWKxWCwWi8XimwXjcwE8UJJQgQAAAABJRU5ErkJggg==";

/** PDFium en Node: lee el PDF con el mismo motor que Chrome. */
let engine: Promise<PdfiumModule> | undefined;
const renderer = createPdfiumRenderer(() => {
  engine ??= (async () => {
    const { init } = await import("@embedpdf/pdfium");
    const wasm = readFileSync(require.resolve("@embedpdf/pdfium/pdfium.wasm"));
    const wasmBinary = wasm.buffer.slice(wasm.byteOffset, wasm.byteOffset + wasm.byteLength);
    const m = (await init({ wasmBinary } as never)) as unknown as PdfiumModule;
    m.PDFiumExt_Init();
    return m;
  })();
  return engine;
});

async function download(page: Page, name: string | RegExp): Promise<Buffer> {
  const link = page.getByRole("link", { name }).first();
  await expect(link).toBeVisible({ timeout: 60_000 });
  const bytes = readFileSync(await (await downloadFrom(page, link)).path());
  if (process.env.LETRAS_DIR)
    writeFileSync(`${process.env.LETRAS_DIR}/${test.info().project.name}-${test.info().title.split(":")[0]}`, bytes);
  return bytes;
}

/** El texto de la primera página, como lo copia un lector, y cuántas imágenes distintas de letras lleva. */
async function look(pdf: Buffer): Promise<{ text: string; painted: number }> {
  const doc = await renderer.open(new Uint8Array(pdf));
  let text: string;
  try {
    text = doc
      .text(0)
      .map((c) => c.ch)
      .join("");
  } finally {
    doc.close();
  }
  const page = (await PDFDocument.load(pdf)).getPage(0);
  const images = page.node.Resources()!.lookup(PDFName.of("XObject"), PDFDict);
  const letters = images.keys().filter((k) => k.decodeText().startsWith("Letras"));
  return { text: text.replace(/\s+/g, " "), painted: new Set(letters.map((k) => images.get(k)!.toString())).size };
}

async function blankPdf(): Promise<Buffer> {
  const doc = await PDFDocument.create();
  doc.addPage([400, 500]);
  return Buffer.from(await doc.save());
}

test("editar.pdf: texto con emojis, chino y árabe", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 1800 });
  await page.goto("/es/editar-pdf");
  await page.getByRole("button", { name: "Empezar con una página en blanco" }).click();
  const sheet = page.locator("svg[data-lienzo]").first();
  await expect(sheet).toBeVisible();
  await page.getByRole("button", { name: "Texto", exact: true }).click();
  await sheet.scrollIntoViewIfNeeded();
  const box = (await sheet.boundingBox())!;
  await sheet.click({ position: { x: box.width * 0.2, y: box.height * 0.2 } });
  await page.getByRole("textbox", { name: "Texto" }).fill("Feliz 🎉🎂 día\n合同 上海 2026 ✓\nمرحبا بالعالم");
  await page.getByRole("button", { name: "Seleccionar y mover" }).click();
  await page.getByRole("button", { name: "Guardar PDF" }).click();
  const seen = await look(await download(page, /Descargar/));
  for (const part of ["Feliz 🎉🎂 día", "合同 上海 2026 ✓", "مرحبا بالعالم"]) expect(seen.text).toContain(part);
  expect(seen.painted).toBe(4); // los emojis, el chino, «✓» y la frase en árabe
});

test("marca.pdf: marca de agua en japonés", async ({ page }) => {
  await page.goto("/es/marca-de-agua-pdf");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "hoja.pdf", mimeType: "application/pdf", buffer: await blankPdf() });
  await page.getByLabel("Texto", { exact: true }).fill("機密 🔒");
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  const seen = await look(await download(page, /Descargar/));
  expect(seen.text).toContain("機密 🔒");
  expect(seen.painted).toBe(1);
});

test("tarjeta.jpg: felicitación con emojis, en imagen y en curva", async ({ page }) => {
  const card = async (text: string) => {
    await page.goto("/es/crear-tarjeta");
    await waitHydrated(page, "[data-collage-stage]");
    await page.locator("[data-card-add-text]").click();
    await page.getByLabel("Texto", { exact: true }).fill(text);
    await page.getByLabel("Curva (arco o sonrisa)").fill("0.6");
    await page.getByLabel("Salida").selectOption("imagen");
    await page.locator("[data-card-create]").click();
    return download(page, /tarjeta-frente\.jpg/);
  };
  // Con los cuadraditos de antes, dos tarjetas con distintos emojis eran la misma imagen.
  const party = await card("🎉🎂🎈");
  expect((await card("🎉🎂🎈")).equals(party)).toBe(true);
  expect((await card("🎁🌈🌞")).equals(party)).toBe(false);
});

test("formulario.pdf: un campo relleno en chino y con emoji", async ({ page }) => {
  const doc = await PDFDocument.create();
  const sheet = doc.addPage([400, 400]);
  const form = doc.getForm();
  form.createTextField("nombre").addToPage(sheet, { x: 20, y: 300, width: 200, height: 24 });
  const notes = form.createTextField("notas");
  notes.enableMultiline();
  notes.addToPage(sheet, { x: 20, y: 180, width: 140, height: 90 });
  notes.setFontSize(12);
  await page.goto("/es/rellenar-pdf");
  await page.locator('input[type="file"][accept=".pdf"]').setInputFiles({
    name: "solicitud.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from(await doc.save({ updateFieldAppearances: false })),
  });
  const paper = page.getByRole("group", { name: "Página 1", exact: true });
  await expect(paper.getByRole("textbox", { name: "nombre" })).toBeVisible({ timeout: 30_000 });
  await paper.getByRole("textbox", { name: "nombre" }).fill("王小明 🎉 José");
  await paper.getByRole("textbox", { name: "notas" }).fill("上海市浦东新区世纪大道一百号\nمرحبا بالعالم");
  await page.getByRole("button", { name: "Guardar PDF" }).click();
  const bytes = await download(page, /Descargar/);
  const saved = (await PDFDocument.load(bytes)).getForm();
  expect(saved.getTextField("nombre").getText()).toBe("王小明 🎉 José");
  // El dibujo del campo lleva las letras pintadas: lo ve igual cualquier lector, tenga o no esas letras.
  for (const name of ["nombre", "notas"]) {
    const drawing = saved.getTextField(name).acroField.getWidgets()[0].getAppearances()!.normal as PDFStream;
    const images = drawing.dict.lookup(PDFName.of("Resources"), PDFDict).lookup(PDFName.of("XObject"), PDFDict);
    expect(images.keys().length).toBeGreaterThan(0);
  }
});

test("collage.pdf: el texto con emojis sale en el PDF", async ({ page }) => {
  await page.goto("/es/crear-collage");
  await waitHydrated(page, "[data-collage-stage]");
  await page.locator("[data-collage-files]").setInputFiles({
    name: "foto.png",
    mimeType: "image/png",
    buffer: Buffer.from(PHOTO, "base64"),
  });
  await expect(page.locator("[data-collage-photo='foto.png']")).toBeVisible();
  await page.getByRole("button", { name: "Añadir texto" }).click();
  await page.getByLabel("Texto", { exact: true }).fill("Verano 🌞 夏 Cádiz");
  await page.locator("[data-collage-create]").click();
  const seen = await look(await download(page, "Descargar collage.pdf"));
  expect(seen.text).toContain("Verano 🌞 夏 Cádiz");
  expect(seen.painted).toBe(1);
});
