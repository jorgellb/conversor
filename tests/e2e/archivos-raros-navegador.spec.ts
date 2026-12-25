// Archivos raros en las herramientas del navegador (2026-12-09): el error dice qué le pasa al archivo y cuál es, sin
// «Algo ha fallado», sin quedarse procesando y sin la salida a «Reparar el PDF» cuando no la tiene (un archivo vacío,
// una foto con extensión .pdf). Y el nombre del resultado sale sin los caracteres que Windows no admite. Después: las
// vistas propias piden la contraseña, collage rechaza la foto enorme, una híbrida que no cabe en el navegador pasa al
// servidor (simulado) y comparar y buscar dicen qué falta.
import { readFileSync } from "node:fs";
import path from "node:path";
import { createDeflate } from "node:zlib";

import { PDFDocument, StandardFonts } from "@cantoo/pdf-lib";
import { expect, test, type Page } from "@playwright/test";

import { JPG, mockServer, PNG } from "./resultado-simulado";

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

/** PDF de muestra de las pruebas de client-tools: uno firmado y otro cifrado para un certificado (D-370). */
const sample = (name: string) => readFileSync(path.join(__dirname, "../../packages/client-tools/test/fixtures", name));

test("un PDF cifrado con un certificado lo dice, sin pedir una contraseña ni ofrecer repararlo", async ({ page }) => {
  for (const slug of ["girar-pdf", "pdf-a-jpg"]) {
    const failure = await failWith(page, slug, [file("Acta.pdf", sample("cifrado-certificado.pdf"))]);
    await expect(failure.getByRole("alert")).toContainText("«Acta.pdf» está cifrado con un certificado o una licencia");
    await expect(failure.getByRole("button", { name: "Reparar el PDF" })).toHaveCount(0);
  }
});

test("al cambiar un PDF firmado, el resultado avisa de que la firma deja de valer", async ({ page }) => {
  await page.goto("/es/girar-pdf");
  await page.locator('input[type="file"]').setInputFiles([file("Contrato.pdf", sample("firmado.pdf"))]);
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.locator("a[download]").first()).toBeVisible({ timeout: 30_000 });
  const note = page.getByText("«Contrato.pdf» lleva una firma digital");
  await expect(note).toBeVisible();
  // Junto a «Descargar» y encima de la vista previa: debajo, en un móvil no se ve.
  await expect(page.locator(".result-preview")).toBeVisible();
  const [above, below] = [await note.boundingBox(), await page.locator(".result-preview").boundingBox()];
  expect(above!.y + above!.height).toBeLessThanOrEqual(below!.y);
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

/** PDF de `pages` hojas con contraseña de apertura «abrir». */
async function lockedPdf(pages: number): Promise<Buffer> {
  const doc = await PDFDocument.load(await pdf(pages));
  doc.encrypt({ userPassword: "abrir", ownerPassword: "dueno" });
  return Buffer.from(await doc.save());
}

/** Escribe una contraseña mala, comprueba el aviso y luego escribe la buena. */
async function typePassword(page: Page, name: string, submit: string) {
  const box = page.getByRole("textbox", { name: `Contraseña de ${name}` });
  await expect(box).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("El archivo está protegido con contraseña.")).toBeVisible();
  await box.fill("mala");
  await page.getByRole("button", { name: submit, exact: true }).click();
  await expect(page.getByText("La contraseña no es correcta.")).toBeVisible({ timeout: 30_000 });
  await box.fill("abrir");
  await page.getByRole("button", { name: submit, exact: true }).click();
  await expect(box).toHaveCount(0, { timeout: 30_000 });
}

async function downloaded(page: Page): Promise<PDFDocument> {
  const link = page.locator("a[download]").first();
  await expect(link).toBeVisible({ timeout: 30_000 });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  return PDFDocument.load(readFileSync(await download.path()));
}

test("montar-pdf pide la contraseña del PDF, lo abre y lo guarda", async ({ page }) => {
  await page.goto("/es/montar-pdf");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles([file("bueno.pdf", await pdf(1)), file("cifrado.pdf", await lockedPdf(2))]);
  await expect(page.locator('[data-column="bueno"]')).toBeVisible({ timeout: 30_000 });
  await typePassword(page, "cifrado.pdf", "Abrir");
  await expect(page.locator('[data-column="cifrado"]')).toBeVisible();
  await page.getByRole("button", { name: "Guardar los documentos" }).click();
  const link = page.locator("a[download]", { hasText: "cifrado" }).first();
  await expect(link).toBeVisible({ timeout: 30_000 });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect((await PDFDocument.load(readFileSync(await download.path()))).getPageCount()).toBe(2);
});

test("montar-pdf deja no añadir un PDF con contraseña", async ({ page }) => {
  await page.goto("/es/montar-pdf");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles([file("cifrado.pdf", await lockedPdf(1))]);
  await expect(page.getByRole("textbox", { name: "Contraseña de cifrado.pdf" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "No añadirlo" }).click();
  await expect(page.locator("[data-pdf-password]")).toHaveCount(0);
  await expect(page.locator("[data-column]")).toHaveCount(0);
});

test("marcadores-pdf pide la contraseña del PDF y guarda los marcadores", async ({ page }) => {
  await page.goto("/es/marcadores-pdf");
  await page.locator('input[type="file"]').setInputFiles([file("cifrado.pdf", await lockedPdf(2))]);
  await typePassword(page, "cifrado.pdf", "Abrir");
  await expect(page.getByText("Este PDF no tiene marcadores.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Página 1 de 2")).toBeVisible();
  await page.getByRole("button", { name: "Añadir", exact: true }).click();
  await page.getByLabel("Título").fill("Inicio");
  await page.getByRole("button", { name: "Guardar el PDF" }).click();
  expect((await downloaded(page)).getPageCount()).toBe(2);
});

test("copiar-de-pdf pide la contraseña del PDF y enseña sus páginas", async ({ page }) => {
  await page.goto("/es/copiar-de-pdf");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles([file("cifrado.pdf", await lockedPdf(2))]);
  await typePassword(page, "cifrado.pdf", "Abrir");
  // Las páginas se pintan al llegar a la vista: basta con la primera para saber que la contraseña abrió el PDF.
  await expect(page.locator('[data-page="1"] canvas[data-rendered="1"]')).toHaveCount(1, { timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Reconocer los bloques" })).toBeEnabled();
});

test("crear-collage rechaza al momento una foto de 20 000 × 20 000 y la pestaña sigue viva", async ({ page }) => {
  await page.goto("/es/crear-collage");
  await page.locator("[data-collage-files]").setInputFiles([file("enorme.png", await hugePng())]);
  await expect(
    page.getByText(
      "enorme.png: La imagen tiene 400 megapíxeles y aquí se admiten 100: redúcela antes con «Redimensionar imagen».",
    ),
  ).toBeVisible({ timeout: 10_000 });
  // Sigue respondiendo: una foto normal entra y el aviso se va.
  await page
    .locator("[data-collage-files]")
    .setInputFiles([{ name: "pequena.png", mimeType: "image/png", buffer: PNG }]);
  await expect(page.getByText("enorme.png: La imagen tiene")).toHaveCount(0, { timeout: 10_000 });
});

test("pdf-a-imagenes: «una sola imagen» que no cabe en el navegador se hace en el servidor", async ({ page }) => {
  // 20 hojas a 300 ppp en una tira: unos 69 MP, más de los 50 del navegador y menos de los 100 del servidor.
  await mockServer(page, "pdf-a-imagenes", [{ name: "hojas.jpg", body: Buffer.from(JPG), type: "image/jpeg" }]);
  await page.goto("/es/pdf-a-imagenes");
  await page.locator('input[type="file"]').setInputFiles([file("hojas.pdf", await pdf(20))]);
  await page.getByLabel(/^Resolución \(ppp/).fill("300");
  await page.getByText("Opciones adicionales", { exact: true }).click();
  await page.getByLabel("Salida").selectOption("una_sola");
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("En el navegador no cabía, así que se ha hecho en el servidor.")).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByRole("link", { name: "Descargar · hojas.jpg" })).toBeVisible();
  await expect(page.locator("[data-tool-failure]")).toHaveCount(0);
});

test("comparar-pdf y buscar-en-pdf dicen qué falta para empezar", async ({ page }) => {
  await page.goto("/es/comparar-pdf");
  const missing = page.locator("[data-compare-missing]");
  await expect(missing).toHaveText(/^Elige los dos PDF/);
  await page.getByLabel("Archivo A (original)").setInputFiles([file("a.pdf", await pdf(1))]);
  await expect(missing).toHaveText("Elige también el archivo B (nuevo): la comparación empieza sola al tener los dos.");

  await page.goto("/es/buscar-en-pdf");
  const search = page.getByRole("button", { name: "Buscar", exact: true });
  await expect(search).toBeDisabled();
  await expect(search).toHaveAccessibleDescription("Añade al menos un PDF para buscar en él.");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles([file("a.pdf", await pdf(1))]);
  await expect(search).toHaveAccessibleDescription("Escribe el texto que quieres buscar.");
  await page.getByLabel("Texto a buscar").fill("Hoja");
  await expect(search).toBeEnabled();
  await search.click();
  await expect(page.getByText("1 resultado")).toBeVisible({ timeout: 30_000 });
});
