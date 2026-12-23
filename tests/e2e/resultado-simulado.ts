// Un trabajo de servidor simulado de principio a fin para las pruebas del resultado (D-314, D-315): la subida tus, la API
// con el trabajo terminado y el servidor de descargas como Caddy (4.4). La CSP y la página son las reales.
import { PDFDocument, StandardFonts } from "@cantoo/pdf-lib";
import { expect, type Locator, type Page, type Route } from "@playwright/test";

export const WEB = process.env.WEB_URL ?? "http://127.0.0.1:3100",
  API = "http://127.0.0.1:8100",
  UP = "http://127.0.0.1:8180",
  FILES = "http://127.0.0.1:8190";
const cors = {
  "Access-Control-Allow-Origin": WEB,
  "Access-Control-Allow-Methods": "GET, POST, PATCH, HEAD, OPTIONS, DELETE",
  "Access-Control-Allow-Headers":
    "Authorization, Content-Type, Accept-Language, Tus-Resumable, Upload-Length, Upload-Offset, Upload-Metadata, Upload-Defer-Length, X-Requested-With, Range",
  "Access-Control-Expose-Headers":
    "Location, Upload-Offset, Upload-Length, Tus-Resumable, Content-Length, Content-Range",
};

export async function pdf(pages: number): Promise<Buffer> {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (let i = 1; i <= pages; i++) doc.addPage([400, 500]).drawText(`Pagina ${i}`, { x: 40, y: 430, size: 32, font });
  return Buffer.from(await doc.save());
}

/** 8 × 8, la mitad izquierda de color y la derecha transparente. */
export const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAYAAADED76LAAAAFElEQVR4nGM4oRH1HxkzoIORoQAA82FJIUi1HNoAAAAASUVORK5CYII=",
  "base64",
);

/** 12 × 8, rojo. */
export const JPG = Buffer.from(
  "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQgFBQQEBQoHBwYIDAoMDAsKCwsNDhIQDQ4RDgsLEBYQERMUFRUVDA8XGBYUGBIUFRT/2wBDAQMEBAUEBQkFBQkUDQsNFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBQUFBT/wAARCAAIAAwDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDwKiiivzI/uM//2Q==",
  "base64",
);

/** Un cuarto de segundo de silencio: 8 kHz, 8 bits, mono. */
export function wav(): Buffer {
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

export type Output = { name: string; body: Buffer; type: string };

/**
 * Subida tus, un trabajo que termina con `outputs` y el servidor de descargas que los sirve (con rangos), cada uno
 * `delay` milisegundos después de pedirlo.
 */
export async function mockServer(page: Page, tool: string, outputs: Output[], delay = 0) {
  const requests: { name: string; range: string | undefined }[] = [];
  let length = 0;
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
    return route.fulfill({
      status: req.method() === "PATCH" ? 204 : 200,
      headers: { ...cors, "Upload-Offset": String(length), "Upload-Length": String(length), "Tus-Resumable": "1.0.0" },
    });
  });
  const done = {
    id: "j1",
    tool,
    status: "succeeded",
    progress: 1,
    message: null,
    error: null,
    expires_at: new Date(Date.now() + 3_600_000).toISOString(),
    inputs: [{ name: "entrada", size: length }],
    outputs: outputs.map((o) => ({
      name: o.name,
      size: o.body.length,
      mime: o.type,
      note: null,
      url_expires_in: 900,
      url: `${FILES}/d/00000000-0000-4000-8000-000000000001/${o.name}?t=firma`,
    })),
  };
  const json = (body: unknown, status = 200) => ({
    status,
    headers: { ...cors, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  await page.route(`${API}/**`, (route: Route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    if (req.method() === "POST" && path === "/v1/jobs")
      return route.fulfill(json({ ...done, status: "queued", progress: 0, outputs: [] }, 201));
    if (path === "/v1/jobs/j1/events") {
      return route.fulfill({
        status: 200,
        headers: { ...cors, "Content-Type": "text/event-stream" },
        body: `event: job\ndata: ${JSON.stringify(done)}\n\n`,
      });
    }
    if (path === "/v1/jobs/j1") return route.fulfill(json(done));
    if (path === "/v1/me") return route.fulfill(json({ email: "ana@ejemplo.test", plan: "free" }));
    return route.fulfill({ status: 404, headers: cors });
  });
  // Como Caddy (4.4): descarga, CORS para la web y misma «site» para pintarla en la página.
  await page.route(`${FILES}/**`, async (route: Route) => {
    const req = route.request();
    const headers = {
      ...cors,
      "Cross-Origin-Resource-Policy": "same-site",
      "Content-Disposition": "attachment",
      "Accept-Ranges": "bytes",
    };
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    const name = decodeURIComponent(new URL(req.url()).pathname.split("/").pop() ?? "");
    const out = outputs.find((o) => o.name === name);
    if (!out) return route.fulfill({ status: 404, headers });
    const range = req.headers().range;
    requests.push({ name, range });
    if (delay) await new Promise((resolve) => setTimeout(resolve, delay));
    const m = range?.match(/^bytes=(\d+)-(\d*)$/);
    if (m) {
      const from = Number(m[1]),
        to = Math.min(out.body.length - 1, m[2] ? Number(m[2]) : out.body.length - 1);
      return route.fulfill({
        status: 206,
        headers: { ...headers, "Content-Type": out.type, "Content-Range": `bytes ${from}-${to}/${out.body.length}` },
        body: out.body.subarray(from, to + 1),
      });
    }
    return route.fulfill({ status: 200, headers: { ...headers, "Content-Type": out.type }, body: out.body });
  });
  return { requests };
}

export type Shared = { title?: string; files: { name: string; type: string; size: number }[] };

/** Un menú de compartir que acepta todo menos ZIP y, si `refuseFirst`, rechaza la primera vez como si la pulsación hubiera caducado. */
export async function fakeShare(page: Page, refuseFirst = false) {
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

function jwt(): string {
  const part = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${part({ alg: "EdDSA" })}.${part({ sub: "u-e2e", exp: Math.floor(Date.now() / 1000) + 900 })}.firma`;
}

/** Una cuenta con la sesión iniciada, sin servidor de cuentas. */
export async function signedIn(page: Page) {
  await page.route("**/api/auth/get-session**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        user: { id: "u-e2e", email: "ana@ejemplo.test", name: "Ana", emailVerified: true },
        session: { id: "s1", userId: "u-e2e", expiresAt: new Date(Date.now() + 86_400_000).toISOString() },
      }),
    }),
  );
  await page.route("**/api/auth/token**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ token: jwt() }) }),
  );
}

/** La imagen ha cargado (la CSP la deja pasar y el navegador la ha decodificado). */
export async function loaded(img: Locator) {
  await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth)).toBeGreaterThan(0);
}
