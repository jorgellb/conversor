// Vista previa del resultado (D-314): lo que sale se ve antes de bajarlo. Las herramientas de navegador, de verdad; las
// de servidor, con el trabajo y el servidor de descargas simulados (resultado-simulado.ts; la CSP sí es la real).
import { expect, test } from "@playwright/test";

import { loaded, mockServer, PNG, pdf, wav } from "./resultado-simulado";

// En WebKit las peticiones del service worker no pasan por page.route: sin él, todas van por la simulación.
test.use({ serviceWorkers: "block" });

test("un PDF del navegador enseña su primera página y cuántas tiene", async ({ page }) => {
  await page.goto("/es/numerar-paginas-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "informe.pdf", mimeType: "application/pdf", buffer: await pdf(3) });
  await page.getByRole("button", { name: "Empezar" }).click();
  const preview = page.locator('[data-preview="pdf"]');
  await expect(preview.getByRole("img", { name: /^Primera página de .+\.pdf$/ })).toBeVisible();
  await expect(preview.locator('canvas[data-rendered="1"]')).toBeVisible({ timeout: 30_000 });
  await expect(preview).toContainText("3 páginas");
  // La página se ha pintado (no es un lienzo en blanco).
  const inked = await preview.locator("canvas").evaluate((c: HTMLCanvasElement) => {
    const d = c.getContext("2d")!.getImageData(0, 0, c.width, c.height).data;
    let dark = 0;
    for (let i = 0; i < d.length; i += 4) if (d[i] < 128) dark++;
    return dark;
  });
  expect(inked).toBeGreaterThan(0);
});

test("con muchas salidas, solo las cuatro primeras llevan vista previa y el ZIP ninguna", async ({ page }) => {
  const photos = Array.from({ length: 6 }, (_, i) => ({ name: `foto-${i + 1}.png`, body: PNG, type: "image/png" }));
  await mockServer(page, "quitar-fondo", [
    ...photos,
    { name: "fotos.zip", body: Buffer.from("PK"), type: "application/zip" },
  ]);
  await page.goto("/es/quitar-fondo");
  await page.locator('input[type="file"]').setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: PNG });
  await page.getByRole("button", { name: "Empezar" }).click();
  const rows = page.locator(".result-file");
  await expect(rows).toHaveCount(7);
  const images = page.locator('[data-preview="image"] img');
  await expect(images).toHaveCount(4);
  for (const [i, img] of (await images.all()).entries()) {
    await expect(img).toHaveAccessibleName(`Vista previa de foto-${i + 1}.png`);
    await loaded(img);
  }
  await expect(rows.filter({ hasText: "fotos.zip" }).locator("[data-preview]")).toHaveCount(0);
  await expect(rows.filter({ hasText: "foto-5.png" }).locator("[data-preview]")).toHaveCount(0);
});

test("una imagen del servidor se ve con los cuadros de la transparencia detrás", async ({ page }) => {
  await mockServer(page, "quitar-fondo", [{ name: "foto-sin-fondo.png", body: PNG, type: "image/png" }]);
  await page.goto("/es/quitar-fondo");
  await page.locator('input[type="file"]').setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: PNG });
  await page.getByRole("button", { name: "Empezar" }).click();
  const img = page.getByRole("img", { name: "Vista previa de foto-sin-fondo.png" });
  await expect(img).toBeVisible();
  await loaded(img);
  expect(await img.evaluate((el) => getComputedStyle(el).backgroundImage)).toContain("conic-gradient");
});

test("de un texto del servidor se pide solo el principio y se enseñan las primeras líneas", async ({ page }) => {
  const lines = Array.from({ length: 2000 }, (_, i) => `Línea ${i + 1} del texto extraído`);
  const { requests } = await mockServer(page, "pdf-a-txt", [
    { name: "texto.txt", body: Buffer.from(lines.join("\n")), type: "text/plain; charset=utf-8" },
  ]);
  await page.goto("/es/pdf-a-txt");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "texto.pdf", mimeType: "application/pdf", buffer: await pdf(1) });
  await page.getByRole("button", { name: "Empezar" }).click();
  const text = page.getByLabel("Principio de texto.txt");
  await expect(text).toBeVisible();
  expect(await text.textContent()).toBe(`${lines.slice(0, 12).join("\n")}\n…`);
  expect(requests).toEqual([{ name: "texto.txt", range: "bytes=0-8191" }]);
});

test("en inglés, un PDF del servidor con sus páginas y uno que no se abre, que lo dice en su recuadro", async ({
  page,
}) => {
  await mockServer(page, "word-a-pdf", [
    { name: "letter.pdf", body: await pdf(2), type: "application/pdf" },
    { name: "broken.pdf", body: Buffer.from("esto no es un PDF"), type: "application/pdf" },
  ]);
  await page.goto("/en/word-to-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "letter.docx", mimeType: "application/octet-stream", buffer: Buffer.from("PK") });
  await page.getByRole("button", { name: "Start" }).click();
  const good = page.locator(".result-file").filter({ hasText: "letter.pdf" });
  await expect(
    good.getByRole("img", { name: "First page of letter.pdf" }).locator('canvas[data-rendered="1"]'),
  ).toBeVisible({ timeout: 30_000 });
  await expect(good).toContainText("2 pages");
  // El roto dice que no se puede enseñar, y se descarga igual.
  const broken = page.locator(".result-file").filter({ hasText: "broken.pdf" });
  await expect(broken.getByRole("link", { name: /broken\.pdf/ })).toBeVisible();
  await expect(broken.locator('[data-preview="pdf"]')).toHaveText("PDFIt can't be shown here. Download it to open it.");
});

test("el audio del servidor se escucha en la página", async ({ page, browserName }) => {
  await mockServer(page, "midi-a-wav", [{ name: "cancion.wav", body: wav(), type: "audio/wav" }]);
  await page.goto("/es/midi-a-wav");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "cancion.mid", mimeType: "audio/midi", buffer: Buffer.from("MThd") });
  await page.getByRole("button", { name: "Empezar" }).click();
  const audio = page.getByLabel("Escuchar cancion.wav");
  await expect(audio).toBeVisible();
  await expect(audio).toHaveAttribute("controls", "");
  // WebKit carga el audio fuera de lo que Playwright intercepta: ahí basta con el reproductor.
  if (browserName !== "webkit")
    await expect.poll(() => audio.evaluate((el: HTMLAudioElement) => el.readyState)).toBeGreaterThan(0);
});

test("con «ahorro de datos», lo del servidor no se descarga para enseñarlo", async ({ page }) => {
  await page.addInitScript(() =>
    Object.defineProperty(navigator, "connection", { configurable: true, get: () => ({ saveData: true }) }),
  );
  const { requests } = await mockServer(page, "quitar-fondo", [
    { name: "foto-sin-fondo.png", body: PNG, type: "image/png" },
  ]);
  await page.goto("/es/quitar-fondo");
  await page.locator('input[type="file"]').setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: PNG });
  await page.getByRole("button", { name: "Empezar" }).click();
  await expect(page.locator("a[download]").first()).toBeAttached();
  // Lo que se cargue tarde (el componente va aparte) también tendría que haber salido ya.
  await page.waitForLoadState("networkidle");
  await expect(page.locator("[data-preview]")).toHaveCount(0);
  expect(requests).toEqual([]);
});
