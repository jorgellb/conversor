// Compartir y copiar el resultado (D-315). El menú de compartir del sistema no existe en un navegador sin pantalla: se
// sustituye `navigator.share` por uno que apunta lo que recibe. El portapapeles, de verdad en Chromium (el único al que
// Playwright da permiso para leerlo).
import { expect, test, type Page } from "@playwright/test";

import { JPG, mockServer, pdf, PNG, WEB } from "./resultado-simulado";

test.use({ serviceWorkers: "block" });

type Shared = { title?: string; files: { name: string; type: string; size: number }[] };

/** Un menú de compartir que acepta todo menos ZIP y, si `refuseFirst`, rechaza la primera vez como si la pulsación hubiera caducado. */
async function fakeShare(page: Page, refuseFirst = false) {
  await page.addInitScript((refuse: boolean) => {
    const w = window as unknown as { __shared: Shared[] };
    w.__shared = [];
    let calls = 0;
    Object.defineProperty(navigator, "canShare", {
      configurable: true,
      value: (data: ShareData) => (data.files ?? []).every((f) => f.type !== "application/zip"),
    });
    Object.defineProperty(navigator, "share", {
      configurable: true,
      value: async (data: ShareData) => {
        if (refuse && calls++ === 0) throw new DOMException("Sin pulsación reciente", "NotAllowedError");
        w.__shared.push({
          title: data.title,
          files: (data.files ?? []).map((f) => ({ name: f.name, type: f.type, size: f.size })),
        });
      },
    });
  }, refuseFirst);
}

const shared = (page: Page) => page.evaluate(() => (window as unknown as { __shared: Shared[] }).__shared);

async function run(page: Page, path: string, input: { name: string; mimeType: string; buffer: Buffer }) {
  await page.goto(path);
  await page.locator('input[type="file"]').setInputFiles(input);
  await page.getByRole("button", { name: "Empezar" }).click();
}

test("«Compartir» pasa el archivo, con su nombre y su tipo, al menú del sistema", async ({ page }) => {
  await fakeShare(page);
  await mockServer(page, "quitar-fondo", [{ name: "foto-sin-fondo.png", body: PNG, type: "application/octet-stream" }]);
  await run(page, "/es/quitar-fondo", { name: "foto.png", mimeType: "image/png", buffer: PNG });
  await page.getByRole("button", { name: "Compartir · foto-sin-fondo.png" }).click();
  await expect
    .poll(() => shared(page))
    .toEqual([
      { title: "foto-sin-fondo.png", files: [{ name: "foto-sin-fondo.png", type: "image/png", size: PNG.length }] },
    ]);
});

test("en la fila del ZIP, «Compartir todos» pasa los archivos sueltos y no el ZIP", async ({ page }) => {
  await fakeShare(page);
  const photos = Array.from({ length: 3 }, (_, i) => ({ name: `foto-${i + 1}.png`, body: PNG, type: "image/png" }));
  await mockServer(page, "quitar-fondo", [
    ...photos,
    { name: "fotos.zip", body: Buffer.from("PK"), type: "application/zip" },
  ]);
  await run(page, "/es/quitar-fondo", { name: "foto.png", mimeType: "image/png", buffer: PNG });
  const zipRow = page.locator(".result-file").filter({ hasText: "fotos.zip" });
  await zipRow.getByRole("button", { name: "Compartir todos" }).click();
  await expect
    .poll(() => shared(page))
    .toEqual([{ files: photos.map((p) => ({ name: p.name, type: "image/png", size: PNG.length })) }]);
  // Cada foto se comparte también sola; el ZIP no se copia.
  await expect(page.getByRole("button", { name: /^Compartir · foto-\d\.png$/ })).toHaveCount(3);
  await expect(zipRow.getByRole("button", { name: /Copiar/ })).toHaveCount(0);
});

test("si la pulsación caduca mientras se descarga, el segundo toque comparte sin volver a descargar", async ({
  page,
}) => {
  await fakeShare(page, true);
  const lines = Array.from({ length: 50 }, (_, i) => `Línea ${i + 1}`).join("\n");
  const { requests } = await mockServer(page, "pdf-a-txt", [
    { name: "texto.txt", body: Buffer.from(lines), type: "text/plain" },
  ]);
  await run(page, "/es/pdf-a-txt", { name: "texto.pdf", mimeType: "application/pdf", buffer: await pdf(1) });
  const button = page.getByRole("button", { name: "Compartir · texto.txt" });
  await button.click();
  await expect(
    page.getByRole("status").filter({ hasText: "Ya está preparado: pulsa otra vez «Compartir»." }),
  ).toBeVisible();
  expect(await shared(page)).toEqual([]);
  await button.click();
  await expect
    .poll(() => shared(page))
    .toEqual([
      { title: "texto.txt", files: [{ name: "texto.txt", type: "text/plain", size: Buffer.byteLength(lines) }] },
    ]);
  // Una sola descarga entera (la vista previa pide solo el principio, con un rango).
  expect(requests.filter((r) => !r.range)).toHaveLength(1);
});

test("sin Web Share (Firefox de escritorio, Chrome en Linux) no sale «Compartir»", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "share", { configurable: true, value: undefined });
    Object.defineProperty(navigator, "canShare", { configurable: true, value: undefined });
  });
  await mockServer(page, "word-a-pdf", [{ name: "carta.pdf", body: await pdf(1), type: "application/pdf" }]);
  await run(page, "/es/word-a-pdf", {
    name: "carta.docx",
    mimeType: "application/octet-stream",
    buffer: Buffer.from("PK"),
  });
  await expect(page.getByRole("link", { name: "Descargar · carta.pdf" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(page.locator('[data-preview="pdf"]')).toBeVisible();
  await expect(page.getByRole("button", { name: /^Compartir/ })).toHaveCount(0);
});

test.describe("portapapeles", () => {
  test.skip(({ browserName }) => browserName !== "chromium", "Playwright solo deja leer el portapapeles en Chromium");

  test("«Copiar texto» deja el texto entero, no solo lo que enseña la vista previa", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: WEB });
    const text = Array.from({ length: 2000 }, (_, i) => `Línea ${i + 1} del texto extraído`).join("\n");
    await mockServer(page, "pdf-a-txt", [{ name: "texto.txt", body: Buffer.from(text), type: "text/plain" }]);
    await run(page, "/es/pdf-a-txt", { name: "texto.pdf", mimeType: "application/pdf", buffer: await pdf(1) });
    const button = page.getByRole("button", { name: "Copiar texto · texto.txt" });
    await button.click();
    await expect(button).toHaveText("Texto copiado");
    await expect(page.getByRole("status").filter({ hasText: "Texto copiado" })).toBeAttached();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(text);
  });

  test("«Copiar imagen» deja un PNG del mismo tamaño, también de un JPG", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: WEB });
    await mockServer(page, "quitar-fondo", [{ name: "foto.jpg", body: JPG, type: "image/jpeg" }]);
    await run(page, "/es/quitar-fondo", { name: "foto.png", mimeType: "image/png", buffer: PNG });
    const button = page.getByRole("button", { name: "Copiar imagen · foto.jpg" });
    await button.click();
    await expect(button).toHaveText("Imagen copiada");
    const pasted = await page.evaluate(async () => {
      const [item] = await navigator.clipboard.read();
      const bitmap = await createImageBitmap(await item.getType("image/png"));
      return { types: item.types, width: bitmap.width, height: bitmap.height };
    });
    expect(pasted).toEqual({ types: ["image/png"], width: 12, height: 8 });
  });

  test("si el archivo ya no se puede descargar, lo dice en vez de copiar nada", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: WEB });
    await mockServer(page, "pdf-a-txt", [{ name: "texto.txt", body: Buffer.from("Hola"), type: "text/plain" }]);
    await run(page, "/es/pdf-a-txt", { name: "texto.pdf", mimeType: "application/pdf", buffer: await pdf(1) });
    await expect(page.getByLabel("Principio de texto.txt")).toBeVisible();
    // La descarga firmada ha caducado.
    await page.route("http://127.0.0.1:8190/**", (route) =>
      route.fulfill({ status: 403, headers: { "Access-Control-Allow-Origin": WEB } }),
    );
    await page.getByRole("button", { name: "Copiar texto · texto.txt" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "No se ha podido copiar." })).toBeVisible();
  });
});
