// Vista previa del resultado (D-314): lo que sale se ve antes de bajarlo. Las herramientas de navegador, de verdad; las
// de servidor, con el trabajo y el servidor de descargas simulados como en pestana-navegador (la CSP sí es la real).
import { PDFDocument, StandardFonts } from "@cantoo/pdf-lib";
import { expect, test, type Locator, type Page, type Route } from "@playwright/test";

const WEB = "http://127.0.0.1:3100", API = "http://127.0.0.1:8100", UP = "http://127.0.0.1:8180", FILES = "http://127.0.0.1:8190";
const cors = {
  "Access-Control-Allow-Origin": WEB, "Access-Control-Allow-Methods": "GET, POST, PATCH, HEAD, OPTIONS, DELETE",
  "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept-Language, Tus-Resumable, Upload-Length, Upload-Offset, Upload-Metadata, Upload-Defer-Length, X-Requested-With, Range",
  "Access-Control-Expose-Headers": "Location, Upload-Offset, Upload-Length, Tus-Resumable, Content-Length, Content-Range",
};

// En WebKit las peticiones del service worker no pasan por page.route: sin él, todas van por la simulación.
test.use({ serviceWorkers: "block" });

async function pdf(pages: number): Promise<Buffer> {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (let i = 1; i <= pages; i++) doc.addPage([400, 500]).drawText(`Pagina ${i}`, { x: 40, y: 430, size: 32, font });
  return Buffer.from(await doc.save());
}

/** 8 × 8, la mitad izquierda de color y la derecha transparente. */
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAYAAADED76LAAAAFElEQVR4nGM4oRH1HxkzoIORoQAA82FJIUi1HNoAAAAASUVORK5CYII=", "base64");

/** Un cuarto de segundo de silencio: 8 kHz, 8 bits, mono. */
function wav(): Buffer {
  const data = Buffer.alloc(2000, 0x80);
  const head = Buffer.alloc(44);
  head.write("RIFF", 0);
  head.writeUInt32LE(36 + data.length, 4);
  head.write("WAVEfmt ", 8);
  head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20);
  head.writeUInt16LE(1, 22);
  head.writeUInt32LE(8000, 24);
  head.writeUInt32LE(8000, 28);
  head.writeUInt16LE(1, 32);
  head.writeUInt16LE(8, 34);
  head.write("data", 36);
  head.writeUInt32LE(data.length, 40);
  return Buffer.concat([head, data]);
}

type Output = { name: string; body: Buffer; type: string };

/** Subida tus, un trabajo que termina con `outputs` y el servidor de descargas que los sirve (con rangos). */
async function mockServer(page: Page, tool: string, outputs: Output[]) {
  const requests: { name: string; range: string | undefined }[] = [];
  let length = 0;
  await page.addInitScript(() => window.localStorage.setItem("conversor:anon", JSON.stringify({ token: "anon-e2e", until: Date.now() + 86_400_000 })));
  await page.route(`${UP}/**`, (route: Route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    if (req.method() === "POST") {
      length = Number(req.headers()["upload-length"]);
      return route.fulfill({ status: 201, headers: { ...cors, Location: `${UP}/files/subida1`, "Tus-Resumable": "1.0.0" } });
    }
    return route.fulfill({ status: req.method() === "PATCH" ? 204 : 200, headers: { ...cors, "Upload-Offset": String(length), "Upload-Length": String(length), "Tus-Resumable": "1.0.0" } });
  });
  const done = {
    id: "j1", tool, status: "succeeded", progress: 1, message: null, error: null,
    expires_at: new Date(Date.now() + 3_600_000).toISOString(), inputs: [{ name: "entrada", size: length }],
    outputs: outputs.map((o) => ({
      name: o.name, size: o.body.length, mime: o.type, note: null, url_expires_in: 900,
      url: `${FILES}/d/00000000-0000-4000-8000-000000000001/${o.name}?t=firma`,
    })),
  };
  const json = (body: unknown, status = 200) => ({ status, headers: { ...cors, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  await page.route(`${API}/**`, (route: Route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    if (req.method() === "POST" && path === "/v1/jobs") return route.fulfill(json({ ...done, status: "queued", progress: 0, outputs: [] }, 201));
    if (path === "/v1/jobs/j1/events") {
      return route.fulfill({ status: 200, headers: { ...cors, "Content-Type": "text/event-stream" }, body: `event: job\ndata: ${JSON.stringify(done)}\n\n` });
    }
    if (path === "/v1/jobs/j1") return route.fulfill(json(done));
    return route.fulfill({ status: 404, headers: cors });
  });
  // Como Caddy (4.4): descarga, CORS para la web y misma «site» para pintarla en la página.
  await page.route(`${FILES}/**`, (route: Route) => {
    const req = route.request();
    const headers = { ...cors, "Cross-Origin-Resource-Policy": "same-site", "Content-Disposition": "attachment", "Accept-Ranges": "bytes" };
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    const name = decodeURIComponent(new URL(req.url()).pathname.split("/").pop() ?? "");
    const out = outputs.find((o) => o.name === name);
    if (!out) return route.fulfill({ status: 404, headers });
    const range = req.headers().range;
    requests.push({ name, range });
    const m = range?.match(/^bytes=(\d+)-(\d*)$/);
    if (m) {
      const from = Number(m[1]), to = Math.min(out.body.length - 1, m[2] ? Number(m[2]) : out.body.length - 1);
      return route.fulfill({ status: 206, headers: { ...headers, "Content-Type": out.type, "Content-Range": `bytes ${from}-${to}/${out.body.length}` }, body: out.body.subarray(from, to + 1) });
    }
    return route.fulfill({ status: 200, headers: { ...headers, "Content-Type": out.type }, body: out.body });
  });
  return { requests };
}

/** La imagen ha cargado (la CSP la deja pasar y el navegador la ha decodificado). */
async function loaded(img: Locator) {
  await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth)).toBeGreaterThan(0);
}

test("un PDF del navegador enseña su primera página y cuántas tiene", async ({ page }) => {
  await page.goto("/es/numerar-paginas-pdf");
  await page.locator('input[type="file"]').setInputFiles({ name: "informe.pdf", mimeType: "application/pdf", buffer: await pdf(3) });
  await page.getByRole("button", { name: "Empezar" }).click();
  const preview = page.locator('[data-preview="pdf"]');
  await expect(preview.getByRole("img", { name: /^Primera página de .+\.pdf$/ })).toBeVisible();
  await expect(preview.locator('canvas[data-rendered="1"]')).toBeVisible();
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
  await mockServer(page, "quitar-fondo", [...photos, { name: "fotos.zip", body: Buffer.from("PK"), type: "application/zip" }]);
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
  const { requests } = await mockServer(page, "pdf-a-txt", [{ name: "texto.txt", body: Buffer.from(lines.join("\n")), type: "text/plain; charset=utf-8" }]);
  await page.goto("/es/pdf-a-txt");
  await page.locator('input[type="file"]').setInputFiles({ name: "texto.pdf", mimeType: "application/pdf", buffer: await pdf(1) });
  await page.getByRole("button", { name: "Empezar" }).click();
  const text = page.getByLabel("Principio de texto.txt");
  await expect(text).toBeVisible();
  expect(await text.textContent()).toBe(`${lines.slice(0, 12).join("\n")}\n…`);
  expect(requests).toEqual([{ name: "texto.txt", range: "bytes=0-8191" }]);
});

test("en inglés, un PDF del servidor con sus páginas y uno que no se abre, sin vista previa", async ({ page }) => {
  await mockServer(page, "word-a-pdf", [
    { name: "letter.pdf", body: await pdf(2), type: "application/pdf" },
    { name: "broken.pdf", body: Buffer.from("esto no es un PDF"), type: "application/pdf" },
  ]);
  await page.goto("/en/word-to-pdf");
  await page.locator('input[type="file"]').setInputFiles({ name: "letter.docx", mimeType: "application/octet-stream", buffer: Buffer.from("PK") });
  await page.getByRole("button", { name: "Start" }).click();
  const good = page.locator(".result-file").filter({ hasText: "letter.pdf" });
  await expect(good.getByRole("img", { name: "First page of letter.pdf" }).locator('canvas[data-rendered="1"]')).toBeVisible();
  await expect(good).toContainText("2 pages");
  // El roto se queda sin vista previa, pero se descarga igual.
  const broken = page.locator(".result-file").filter({ hasText: "broken.pdf" });
  await expect(broken.getByRole("link", { name: /broken\.pdf/ })).toBeVisible();
  await expect(broken.locator("[data-preview]")).toHaveCount(0);
});

test("el audio del servidor se escucha en la página", async ({ page, browserName }) => {
  await mockServer(page, "midi-a-wav", [{ name: "cancion.wav", body: wav(), type: "audio/wav" }]);
  await page.goto("/es/midi-a-wav");
  await page.locator('input[type="file"]').setInputFiles({ name: "cancion.mid", mimeType: "audio/midi", buffer: Buffer.from("MThd") });
  await page.getByRole("button", { name: "Empezar" }).click();
  const audio = page.getByLabel("Escuchar cancion.wav");
  await expect(audio).toBeVisible();
  await expect(audio).toHaveAttribute("controls", "");
  // WebKit carga el audio fuera de lo que Playwright intercepta: ahí basta con el reproductor.
  if (browserName !== "webkit") await expect.poll(() => audio.evaluate((el: HTMLAudioElement) => el.readyState)).toBeGreaterThan(0);
});

test("con «ahorro de datos», lo del servidor no se descarga para enseñarlo", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(navigator, "connection", { configurable: true, get: () => ({ saveData: true }) }));
  const { requests } = await mockServer(page, "quitar-fondo", [{ name: "foto-sin-fondo.png", body: PNG, type: "image/png" }]);
  await page.goto("/es/quitar-fondo");
  await page.locator('input[type="file"]').setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: PNG });
  await page.getByRole("button", { name: "Empezar" }).click();
  await expect(page.locator("a[download]").first()).toBeAttached();
  // Lo que se cargue tarde (el componente va aparte) también tendría que haber salido ya.
  await page.waitForLoadState("networkidle");
  await expect(page.locator("[data-preview]")).toHaveCount(0);
  expect(requests).toEqual([]);
});
