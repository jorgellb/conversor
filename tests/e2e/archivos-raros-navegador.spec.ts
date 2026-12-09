// Archivos raros en las herramientas del navegador (2026-12-09): el error dice qué le pasa al archivo y cuál es, sin
// «Algo ha fallado», sin quedarse procesando y sin la salida a «Reparar el PDF» cuando no la tiene (un archivo vacío,
// una foto con extensión .pdf). Y el nombre del resultado sale sin los caracteres que Windows no admite.
import { readFileSync } from "node:fs";
import { createDeflate } from "node:zlib";

import { PDFDocument, StandardFonts } from "@cantoo/pdf-lib";
import { expect, test, type Page } from "@playwright/test";

import { PNG } from "./resultado-simulado";

async function pdf(pages: number): Promise<Buffer> {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (let i = 1; i <= pages; i++) doc.addPage([400, 500]).drawText(`Hoja ${i}`, { x: 40, y: 250, size: 18, font });
  return Buffer.from(await doc.save({ addDefaultPage: false }));
}

/** Los primeros bytes de un PDF válido y luego basura (una descarga cortada). */
async function cutPdf(): Promise<Buffer> {
  const garbage = Buffer.from(Array.from({ length: 4000 }, (_, i) => (i * 7919) & 255));
  return Buffer.concat([(await pdf(3)).subarray(0, 300), garbage]);
}

function crc32(buf: Buffer): number {
  let crc = 0xffffffff;
  for (const byte of buf) {
    let c = (crc ^ byte) & 0xff;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    crc = (crc >>> 8) ^ c;
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function chunk(type: string, data: Buffer): Buffer {
  const out = Buffer.alloc(12 + data.length);
  out.writeUInt32BE(data.length, 0);
  out.write(type, 4, "latin1");
  data.copy(out, 8);
  out.writeUInt32BE(crc32(out.subarray(4, 8 + data.length)), 8 + data.length);
  return out;
}

/** PNG gris de 20 000 × 20 000 que comprimido ocupa unos 400 KB y decodificado pediría 1,6 GB (por tramos, sin 400 MB). */
async function hugePng(): Promise<Buffer> {
  const side = 20000;
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(side, 0);
  ihdr.writeUInt32BE(side, 4);
  ihdr[8] = 8; // 8 bits, gris
  const row = Buffer.alloc(side + 1, 0x80);
  row[0] = 0;
  const deflate = createDeflate({ level: 9 });
  const parts: Buffer[] = [];
  deflate.on("data", (part: Buffer) => parts.push(part));
  const done = new Promise((resolve) => deflate.on("end", resolve));
  for (let y = 0; y < side; y++)
    if (!deflate.write(row)) await new Promise((resolve) => deflate.once("drain", resolve));
  deflate.end();
  await done;
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  return Buffer.concat([
    signature,
    chunk("IHDR", ihdr),
    chunk("IDAT", Buffer.concat(parts)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

const file = (name: string, buffer: Buffer) => ({ name, mimeType: "application/octet-stream", buffer });

/** Elige el archivo, empieza y devuelve el aviso del error (que no debe tardar: nada se queda procesando). */
async function failWith(page: Page, slug: string, files: ReturnType<typeof file>[]) {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(String(err)));
  await page.goto(`/es/${slug}`);
  await page.locator('input[type="file"]').setInputFiles(files);
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  const failure = page.locator("[data-tool-failure]");
  await expect(failure).toBeVisible({ timeout: 20_000 });
  await expect(failure.getByRole("alert")).not.toHaveText("Algo ha fallado. Inténtalo de nuevo.");
  expect(errors).toEqual([]);
  return failure;
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) =>
      console.error(`CSP ${e.violatedDirective} ${e.blockedURI}`),
    );
  });
});

test("un PDF cortado dice cuál es y que se puede reparar (antes, «Algo ha fallado» al unir)", async ({ page }) => {
  const failure = await failWith(page, "unir-pdf", [
    file("bueno.pdf", await pdf(2)),
    file("cortado.pdf", await cutPdf()),
  ]);
  await expect(failure).toHaveAttribute("data-tool-failure", "CORRUPT_FILE");
  await expect(failure.getByRole("alert")).toHaveText(
    "«cortado.pdf» no tiene ninguna página legible: si está cortado o dañado, prueba con «Reparar PDF».",
  );
  await expect(failure.getByRole("button", { name: "Reparar el PDF" })).toBeVisible();
});

test("una foto con extensión .pdf dice lo que es por dentro, sin ofrecer repararla", async ({ page }) => {
  const failure = await failWith(page, "girar-pdf", [file("foto.pdf", PNG)]);
  await expect(failure).toHaveAttribute("data-tool-failure", "UNSUPPORTED_FORMAT");
  await expect(failure.getByRole("alert")).toHaveText(
    "«foto.pdf» es en realidad un archivo PNG: elige el archivo correcto o conviértelo antes.",
  );
  await expect(failure.getByRole("button", { name: "Reparar el PDF" })).toHaveCount(0);
});

test("un archivo vacío dice que está vacío, también en una imagen", async ({ page }) => {
  let failure = await failWith(page, "dividir-pdf", [file("vacio.pdf", Buffer.alloc(0))]);
  await expect(failure.getByRole("alert")).toHaveText(
    "«vacio.pdf» está vacío (0 bytes): vuelve a descargarlo o a guardarlo.",
  );
  await expect(failure.getByRole("button", { name: "Reparar el PDF" })).toHaveCount(0);
  failure = await failWith(page, "png-a-jpg", [file("vacia.png", Buffer.alloc(0))]);
  await expect(failure.getByRole("alert")).toContainText("«vacia.png» está vacío (0 bytes)");
});

test("un PDF sin páginas en pdf-a-jpg no devuelve un ZIP vacío", async ({ page }) => {
  const empty = Buffer.from(await (await PDFDocument.create()).save({ addDefaultPage: false }));
  const failure = await failWith(page, "pdf-a-jpg", [file("cero.pdf", empty)]);
  await expect(failure.getByRole("alert")).toContainText("«cero.pdf» no tiene ninguna página");
});

test("una imagen de 20 000 × 20 000 se rechaza al momento y la pestaña sigue viva", async ({ page }) => {
  const failure = await failWith(page, "png-a-jpg", [file("enorme.png", await hugePng())]);
  await expect(failure).toHaveAttribute("data-tool-failure", "LIMIT_EXCEEDED");
  await expect(failure.getByRole("alert")).toHaveText(
    "La imagen tiene 400 megapíxeles y aquí se admiten 100: redúcela antes con «Redimensionar imagen».",
  );
  // La página responde: se puede quitar el archivo y elegir otro.
  await page.getByRole("button", { name: "Quitar enorme.png" }).click();
  await expect(page.locator(".file-row")).toHaveCount(0);
});

test("el nombre del resultado sale sin los caracteres que Windows no admite", async ({ page }) => {
  await page.goto("/es/girar-pdf");
  await page.locator('input[type="file"]').setInputFiles([file('acta: "final" v2?.pdf', await pdf(1))]);
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  const link = page.locator("a[download]").first();
  await expect(link).toBeVisible({ timeout: 30_000 });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(download.suggestedFilename()).toBe("acta_ _final_ v2_.pdf");
  expect((await PDFDocument.load(readFileSync(await download.path()))).getPageCount()).toBe(1);
});

test("montar-pdf avisa al elegir una imagen vacía o un PDF con extensión .png, sin añadir la columna", async ({
  page,
}) => {
  await page.goto("/es/montar-pdf");
  const input = page.locator('input[type="file"]').first();
  await input.setInputFiles([file("vacia.png", Buffer.alloc(0))]);
  await expect(page.getByRole("alert").filter({ hasText: "vacia.png" })).toHaveText(
    "«vacia.png» está vacío (0 bytes): vuelve a descargarlo o a guardarlo.",
  );
  await input.setInputFiles([file("hoja.png", await pdf(1))]);
  await expect(page.getByRole("alert").filter({ hasText: "hoja.png" })).toHaveText(
    "«hoja.png» es en realidad un archivo PDF: elige el archivo correcto o conviértelo antes.",
  );
  await expect(page.locator("[data-column]")).toHaveCount(0);
});
