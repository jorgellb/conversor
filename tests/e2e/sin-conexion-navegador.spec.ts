// Sin conexión (D-287): lo que promete la página de las herramientas de navegador, y qué pasa si la red se corta a mitad.
import { expect, test, type Page } from "@playwright/test";
import { PDFDocument } from "@cantoo/pdf-lib";

async function pdf(): Promise<Buffer> {
  const doc = await PDFDocument.create();
  doc.addPage([200, 200]).drawText("Hola", { x: 20, y: 100 });
  return Buffer.from(await doc.save());
}

async function run(page: Page) {
  await page
    .locator("main input[type=file]")
    .first()
    .setInputFiles({ name: "uno.pdf", mimeType: "application/pdf", buffer: await pdf() });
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
  // Junto al aviso, «Reintentar» repite la tarea (D-335).
  await page.getByRole("button", { name: "Reintentar", exact: true }).click();
  await expect(page.getByRole("region", { name: "Resultado" })).toBeVisible({ timeout: 30_000 });
});

test("la red se corta con el motor ya cargado: se explica y se recupera", async ({ browser }) => {
  // Sin service worker, que pediría el archivo por su cuenta y `page.route` no lo vería.
  const page = await (
    await browser.newContext({ serviceWorkers: "block", baseURL: test.info().project.use.baseURL })
  ).newPage();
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
  page.on("request", (r) => {
    if (r.url().includes("_rsc=")) prefetched.push(r.url());
  });
  await page.goto("/es/herramientas-pdf");
  await page.waitForLoadState("networkidle");
  await page.mouse.wheel(0, 3000);
  await page.waitForTimeout(500);
  expect(prefetched).toEqual([]);
});

test("sin conexión, una página no guardada lo dice en su idioma, enlaza las guardadas y se carga sola al volver la red (D-308)", async ({
  page,
  context,
}) => {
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

test("cada idioma enlaza su manifiesto, con sus iconos, y Chromium da la app por instalable (D-309)", async ({
  page,
  context,
}) => {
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
  // Chromium entiende todo el manifiesto, también «Compartir» y «Abrir con» (D-310).
  expect((await cdp.send("Page.getAppManifest")).errors).toEqual([]);
});

test("compartir archivos con la app los abre en convertir-archivo, una sola vez (D-310)", async ({ page }) => {
  await page.goto("/en/file-converter");
  await page.evaluate(() => navigator.serviceWorker.ready.then((r) => r.active));
  await page.reload();
  expect(await page.evaluate(() => Boolean(navigator.serviceWorker.controller))).toBe(true);
  // Como Android al compartir: un envío multipart a la dirección del manifiesto, que recibe el service worker.
  const { share_target: target } = await page.request.get("/en/manifest.webmanifest").then((r) => r.json());
  await page.evaluate((action: string) => {
    document.body.insertAdjacentHTML(
      "beforeend",
      `<form id="share" method="post" enctype="multipart/form-data" action="${action}"><input type="file" name="files" multiple></form>`,
    );
  }, target.action);
  const bytes = await pdf();
  await page.locator("#share input").setInputFiles([
    { name: "uno.pdf", mimeType: "application/pdf", buffer: bytes },
    { name: "dos.pdf", mimeType: "application/pdf", buffer: bytes },
  ]);
  await page.evaluate(() => (document.getElementById("share") as HTMLFormElement).submit());
  await expect(page.locator("[data-converter-kind]")).toHaveText("They are 2 PDF files.");
  await expect(page).toHaveURL(/\/en\/file-converter$/);
  await expect(page.locator('[data-converter-to="jpg"]')).toBeVisible();
  expect(await page.evaluate(async () => (await (await caches.open("conversor-compartido")).keys()).length)).toBe(0);
  // Elegida una conversión, los archivos compartidos ya están puestos.
  await page.locator('[data-converter-to="jpg"]').click();
  await expect(page.getByText("uno.pdf")).toBeVisible();
  await expect(page.getByText("dos.pdf")).toBeVisible();
});

test("sin service worker que lo reciba, compartir abre convertir-archivo diciendo que no ha llegado (D-310)", async ({
  page,
}) => {
  const res = await page.request.post("/es/compartir", {
    multipart: { files: { name: "uno.pdf", mimeType: "application/pdf", buffer: await pdf() } },
    maxRedirects: 0,
  });
  expect(res.status()).toBe(303);
  expect(res.headers()["location"]).toBe("/es/convertir-archivo?compartido=0");
  await page.goto(res.headers()["location"]);
  await expect(page.getByRole("alert").filter({ hasText: "No han llegado los archivos compartidos" })).toBeVisible();
  await expect(page).toHaveURL(/\/es\/convertir-archivo$/);
  // Elegirlos aquí quita el aviso.
  await page
    .locator("[data-converter-files]")
    .setInputFiles({ name: "uno.pdf", mimeType: "application/pdf", buffer: await pdf() });
  await expect(page.locator("[data-converter-kind]")).toHaveText("Es un archivo PDF.");
  await expect(page.locator("[data-shared-missing]")).toHaveCount(0);
});

test("«Abrir con» la app instalada pone el archivo en convertir-archivo (D-310)", async ({ page }) => {
  // Chromium de escritorio pasa los archivos por `launchQueue` al abrir la página del manifiesto (file_handlers). El suyo
  // es de solo lectura: se tapa con uno que guarda el consumidor para llamarlo como lo haría al abrir un archivo.
  await page.addInitScript(() => {
    Object.defineProperty(window, "launchQueue", {
      configurable: true,
      value: {
        setConsumer: (fn: unknown) => {
          (window as unknown as { launch: unknown }).launch = fn;
        },
      },
    });
  });
  await page.goto("/es/convertir-archivo");
  await page.waitForFunction(() => typeof (window as unknown as { launch?: unknown }).launch === "function");
  await page.evaluate(
    (b64: string) => {
      const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      const launch = (window as unknown as { launch: (p: unknown) => void }).launch;
      launch({
        files: [{ kind: "file", getFile: async () => new File([bytes], "abierto.pdf", { type: "application/pdf" }) }],
      });
    },
    (await pdf()).toString("base64"),
  );
  await expect(page.locator("[data-converter-kind]")).toHaveText("Es un archivo PDF.");
});
