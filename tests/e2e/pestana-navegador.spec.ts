// La pestaña dice cómo va la tarea y avisa antes de cerrarla (D-313), con el servidor de trabajos simulado como en
// flujos-f1: el trabajo se queda «en marcha» al 42 % hasta que la prueba lo termina.
import { PDFDocument } from "@cantoo/pdf-lib";
import { expect, test, type Page, type Route } from "@playwright/test";

const WEB = "http://127.0.0.1:3100",
  API = "http://127.0.0.1:8100",
  UP = "http://127.0.0.1:8180";
const cors = {
  "Access-Control-Allow-Origin": WEB,
  "Access-Control-Allow-Methods": "GET, POST, PATCH, HEAD, OPTIONS, DELETE",
  "Access-Control-Allow-Headers":
    "Authorization, Content-Type, Accept-Language, Tus-Resumable, Upload-Length, Upload-Offset, Upload-Metadata, Upload-Defer-Length, X-Requested-With",
  "Access-Control-Expose-Headers": "Location, Upload-Offset, Upload-Length, Tus-Resumable",
};

// En WebKit las peticiones del service worker no pasan por page.route: sin él, todas van por la simulación.
test.use({ serviceWorkers: "block" });

async function pdf(): Promise<Buffer> {
  const doc = await PDFDocument.create();
  doc.addPage([400, 500]);
  return Buffer.from(await doc.save());
}

/** Subida tus y un trabajo que sigue al 42 % hasta que `job.status` cambia (los eventos se cortan y la página consulta). */
async function mockServer(page: Page, tool: string) {
  const job = { status: "running" as "running" | "succeeded" | "failed" };
  let uploaded = 0,
    length = 0;
  await page.addInitScript(() =>
    window.localStorage.setItem(
      "conversor:anon",
      JSON.stringify({ token: "anon-e2e", until: Date.now() + 86_400_000 }),
    ),
  );
  await page.route(`${UP}/**`, (route: Route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    if (req.method() === "POST") {
      length = Number(req.headers()["upload-length"]);
      return route.fulfill({
        status: 201,
        headers: { ...cors, Location: `${UP}/files/subida1`, "Tus-Resumable": "1.0.0" },
      });
    }
    // WebKit no da a la prueba el cuerpo de la subida: lo subido es lo que se anunció al crearla.
    if (req.method() === "PATCH") uploaded = length;
    return route.fulfill({
      status: req.method() === "PATCH" ? 204 : 200,
      headers: {
        ...cors,
        "Upload-Offset": String(uploaded),
        "Upload-Length": String(uploaded),
        "Tus-Resumable": "1.0.0",
      },
    });
  });
  const view = (status: string, progress: number) => ({
    id: "j1",
    tool,
    status,
    progress,
    message: null,
    error: status === "failed" ? { code: "INTERNAL", message: "" } : null,
    expires_at: new Date(Date.now() + 3_600_000).toISOString(),
    inputs: [{ name: "entrada", size: uploaded }],
    outputs:
      status === "succeeded"
        ? [
            {
              name: "salida.docx",
              size: 10,
              mime: "application/octet-stream",
              note: null,
              url: "http://127.0.0.1:8190/d/00000000-0000-4000-8000-000000000001/salida.docx?t=firma",
              url_expires_in: 900,
            },
          ]
        : [],
  });
  const json = (body: unknown, status = 200) => ({
    status,
    headers: { ...cors, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  await page.route(`${API}/**`, (route: Route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    if (req.method() === "POST" && path === "/v1/jobs") return route.fulfill(json(view("queued", 0), 201));
    if (path === "/v1/jobs/j1/events") {
      const events = [view("queued", 0), view("running", 0.42)]
        .map((v) => `event: job\ndata: ${JSON.stringify(v)}\n\n`)
        .join("");
      return route.fulfill({ status: 200, headers: { ...cors, "Content-Type": "text/event-stream" }, body: events });
    }
    if (path === "/v1/jobs/j1") return route.fulfill(json(view(job.status, job.status === "running" ? 0.42 : 1)));
    return route.fulfill({ status: 404, headers: cors });
  });
  return job;
}

/** La pestaña pasa a segundo plano o vuelve (Playwright siempre la tiene a la vista). */
async function setHidden(page: Page, hidden: boolean) {
  await page.evaluate((h) => {
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (h ? "hidden" : "visible") });
    Object.defineProperty(document, "hidden", { configurable: true, get: () => h });
    document.dispatchEvent(new Event("visibilitychange"));
  }, hidden);
}

/** Si cerrar o recargar pediría confirmación. */
const asksBeforeLeaving = (page: Page) =>
  page.evaluate(() => {
    const e = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(e);
    return e.defaultPrevented;
  });

test("mientras sube y procesa, la pestaña lleva el porcentaje; si termina en segundo plano dice «Listo» hasta volver", async ({
  page,
}) => {
  const job = await mockServer(page, "pdf-a-word");
  await page.goto("/es/pdf-a-word");
  const base = await page.title();
  expect(base).toMatch(/^PDF a Word/);
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "texto.pdf", mimeType: "application/pdf", buffer: await pdf() });
  await page.getByRole("button", { name: "Empezar" }).click();
  await expect(page).toHaveTitle(`42 % · ${base}`);
  expect(await asksBeforeLeaving(page)).toBe(true);

  await setHidden(page, true);
  job.status = "succeeded";
  await expect(page).toHaveTitle(`✓ Listo · ${base}`, { timeout: 15_000 });
  await expect(page.locator("a[download]").first()).toBeAttached();
  expect(await asksBeforeLeaving(page)).toBe(false);
  await setHidden(page, false);
  await expect(page).toHaveTitle(base);
});

test("en inglés, si falla en segundo plano la pestaña lo dice; si se está mirando, el título no cambia", async ({
  page,
}) => {
  const job = await mockServer(page, "pdf-a-word");
  await page.goto("/en/pdf-to-word");
  const base = await page.title();
  const file = { name: "text.pdf", mimeType: "application/pdf", buffer: await pdf() };
  await page.locator('input[type="file"]').setInputFiles(file);
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page).toHaveTitle(`42% · ${base}`);
  await setHidden(page, true);
  job.status = "failed";
  await expect(page).toHaveTitle(`✗ Failed · ${base}`, { timeout: 15_000 });
  await setHidden(page, false);
  await expect(page).toHaveTitle(base);

  // Con la pestaña a la vista, al terminar vuelve el título de la página.
  job.status = "running";
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page).toHaveTitle(`42% · ${base}`);
  job.status = "succeeded";
  await expect(page.locator("a[download]").first()).toBeAttached({ timeout: 15_000 });
  await expect(page).toHaveTitle(base);
});

test("una tarea rápida del navegador no toca el título ni pregunta al salir", async ({ page }) => {
  await page.goto("/es/numerar-paginas-pdf");
  const base = await page.title();
  const input = page.locator('input[type="file"]');
  // La primera carga el motor de PDF, que con la máquina ocupada puede pasar del segundo: se mira la segunda.
  await input.setInputFiles({ name: "previa.pdf", mimeType: "application/pdf", buffer: await pdf() });
  await page.getByRole("button", { name: "Empezar" }).click();
  await expect(page.locator("a[download]").first()).toBeAttached();
  await expect(page).toHaveTitle(base);
  const titles: string[] = [];
  await page.exposeFunction("tituloCambiado", (t: string) => titles.push(t));
  await page.evaluate(() => {
    const title = document.querySelector("title")!;
    new MutationObserver(() =>
      (window as unknown as { tituloCambiado: (t: string) => void }).tituloCambiado(document.title),
    ).observe(title, { childList: true, characterData: true, subtree: true });
  });
  await input.setInputFiles({ name: "hoja.pdf", mimeType: "application/pdf", buffer: await pdf() });
  await expect(page.locator("a[download]")).toHaveCount(0);
  await page.getByRole("button", { name: "Empezar" }).click();
  await expect(page.locator("a[download]").first()).toBeAttached();
  expect(await asksBeforeLeaving(page)).toBe(false);
  expect(await page.title()).toBe(base);
  expect(titles).toEqual([]);
});

test("al ir a otra página de la web a medias, la nueva lleva su título", async ({ page }) => {
  await mockServer(page, "pdf-a-word");
  await page.goto("/es/pdf-a-word");
  const base = await page.title();
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "texto.pdf", mimeType: "application/pdf", buffer: await pdf() });
  await page.getByRole("button", { name: "Empezar" }).click();
  await expect(page).toHaveTitle(`42 % · ${base}`);
  // La búsqueda de la cabecera navega dentro de la web, sin recargar.
  await page.getByRole("button", { name: "Buscar herramientas" }).click();
  await page.getByRole("combobox", { name: "Buscar una herramienta" }).fill("unir pdf");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/es\/unir-pdf$/);
  await expect(page).toHaveTitle(/^Unir PDF/);
  // Al volver, la tarea se recupera (D-279) y la pestaña sigue con su porcentaje.
  await page.goBack();
  await expect(page).toHaveTitle(`42 % · ${base}`);
});
