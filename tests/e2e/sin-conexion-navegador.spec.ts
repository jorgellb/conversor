// Sin conexión (D-287): lo que promete la página de las herramientas de navegador, y qué pasa si la red se corta a mitad.
import { expect, test, type Page } from "@playwright/test";
import { PDFDocument } from "@cantoo/pdf-lib";

async function pdf(): Promise<Buffer> {
  const doc = await PDFDocument.create();
  doc.addPage([200, 200]).drawText("Hola", { x: 20, y: 100 });
  return Buffer.from(await doc.save());
}

async function run(page: Page) {
  await page.locator("main input[type=file]").first().setInputFiles({ name: "uno.pdf", mimeType: "application/pdf", buffer: await pdf() });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
}

for (const slug of ["numerar-paginas-pdf", "pdf-a-jpg"]) {
  test(`${slug}: usada una vez, funciona sin conexión también al recargar`, async ({ page, context }) => {
    await page.goto(`/es/${slug}`);
    await page.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active));
    // La primera visita la sirve la red: con el service worker activo, la página y su código quedan guardados.
    await page.reload();
    await run(page);
    await expect(page.getByRole("region", { name: "Resultado" })).toBeVisible({ timeout: 30_000 });
    await context.setOffline(true);
    await page.reload();
    await run(page);
    await expect(page.getByRole("region", { name: "Resultado" })).toBeVisible({ timeout: 30_000 });
  });
}

test("sin red y sin haberla usado lo explica, y al volver la red funciona sin recargar", async ({ page, context }) => {
  await page.goto("/es/pdf-a-jpg");
  await page.waitForLoadState("load");
  await context.setOffline(true);
  await run(page);
  await expect(page.getByRole("alert").filter({ hasText: "Problema de conexión" })).toBeVisible();
  await context.setOffline(false);
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByRole("region", { name: "Resultado" })).toBeVisible({ timeout: 30_000 });
});

test("la red se corta con el motor ya cargado: se explica y se recupera", async ({ browser }) => {
  // Sin service worker, que pediría el archivo por su cuenta y `page.route` no lo vería.
  const page = await (await browser.newContext({ serviceWorkers: "block", baseURL: test.info().project.use.baseURL })).newPage();
  let blocked = true;
  await page.route(/\/codecs\/pdfium-/, (route) => (blocked ? route.abort("internetdisconnected") : route.continue()));
  await page.goto("/es/pdf-a-jpg");
  await run(page);
  await expect(page.getByRole("alert").filter({ hasText: "Problema de conexión" })).toBeVisible();
  blocked = false;
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByRole("region", { name: "Resultado" })).toBeVisible({ timeout: 30_000 });
});

test("ninguna página precarga las que enlaza", async ({ page }) => {
  const prefetched: string[] = [];
  page.on("request", (r) => { if (r.url().includes("_rsc=")) prefetched.push(r.url()); });
  await page.goto("/es/herramientas-pdf");
  await page.waitForLoadState("networkidle");
  await page.mouse.wheel(0, 3000);
  await page.waitForTimeout(500);
  expect(prefetched).toEqual([]);
});

test("sin conexión, una página no guardada lo dice en su idioma, enlaza las guardadas y se carga sola al volver la red (D-308)", async ({ page, context }) => {
  await page.goto("/en/pdf-to-jpg");
  await page.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active));
  await page.reload();
  const saved = (await page.title()).replace(/\s+\|[^|]*$/, "");
  await context.setOffline(true);

  // En inglés, no la portada en español de antes.
  await page.goto("/en/compress-pdf");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("You're offline");
  await expect(page.getByRole("link", { name: "Try again" })).toHaveAttribute("href", "/en/compress-pdf");
  await page.getByRole("link", { name: saved, exact: true }).click();
  await expect(page).toHaveURL(/\/en\/pdf-to-jpg$/);
  await expect(page.locator("main input[type=file]").first()).toBeAttached();

  // En español no hay ninguna guardada: no ofrece la lista.
  await page.goto("/es/comprimir-pdf");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sin conexión");
  await expect(page.getByRole("heading", { name: "Páginas guardadas" })).toHaveCount(0);

  await context.setOffline(false);
  await expect(page.getByRole("heading", { level: 1 })).not.toHaveText("Sin conexión");
  await expect(page).toHaveURL(/\/es\/comprimir-pdf$/);
  await expect(page.locator("main input[type=file]").first()).toBeAttached();
});

test("cada idioma enlaza su manifiesto, con sus iconos, y Chromium da la app por instalable (D-309)", async ({ page, context }) => {
  await page.goto("/en/merge-pdf");
  await page.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active));
  await expect(page.locator('link[rel="manifest"]')).toHaveAttribute("href", "/en/manifest.webmanifest");
  await expect(page.locator('link[rel="apple-touch-icon"]')).toHaveAttribute("sizes", "180x180");
  const res = await page.request.get("/en/manifest.webmanifest");
  expect(res.headers()["content-type"]).toContain("application/manifest+json");
  const manifest = await res.json();
  expect(manifest).toMatchObject({ start_url: "/en", lang: "en", id: "/" });
  for (const icon of manifest.icons) expect((await page.request.get(icon.src)).ok(), icon.src).toBe(true);
  expect((await page.request.get("/es/manifest.webmanifest").then((r) => r.json())).start_url).toBe("/es");
  expect((await page.request.get("/fr/manifest.webmanifest")).status()).toBe(404);
  const cdp = await context.newCDPSession(page);
  expect((await cdp.send("Page.getInstallabilityErrors")).installabilityErrors).toEqual([]);
});
