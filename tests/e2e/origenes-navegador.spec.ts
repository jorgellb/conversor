import { expect, test, type Page, type Route } from "@playwright/test";
import { PDFDocument } from "@cantoo/pdf-lib";

import { waitHydrated } from "./hidratado";

// D-298: además del propio equipo, el archivo puede llegar de un enlace (lo descarga la API, aquí simulada; sus reglas las
// prueba pytest en tests/test_importar_enlace.py) o del portapapeles. Google Drive, Dropbox y OneDrive solo salen con su
// flag y sus claves, que esta web de pruebas no tiene.
const WEB = process.env.WEB_URL ?? "http://127.0.0.1:3100", API = "http://127.0.0.1:8100";
const cors = {
  "Access-Control-Allow-Origin": WEB, "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept-Language", "Access-Control-Expose-Headers": "X-File-Name, Retry-After, X-Request-ID",
};

// En WebKit, desde que el service worker controla la página, sus peticiones (también las de la API, que él deja pasar) no
// llegan a `page.route` y saldrían a la red de verdad.
test.use({ serviceWorkers: "block" });

async function pdf(): Promise<Buffer> {
  const doc = await PDFDocument.create();
  doc.addPage([200, 200]);
  return Buffer.from(await doc.save());
}

/** Sesión anónima ya hecha (sin Turnstile) y `/v1/import/url` contestado por la prueba. Devuelve lo que la web le pide. */
async function mockImport(page: Page, answer: (url: string) => { status: number; name?: string; body?: Buffer; error?: { code: string; message: string } }) {
  const asked: { url: string; authorization: string | undefined }[] = [];
  await page.addInitScript(() => window.localStorage.setItem("conversor:anon", JSON.stringify({ token: "anon-e2e", until: Date.now() + 86_400_000 })));
  await page.route(`${API}/v1/import/url`, (route: Route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    const { url } = req.postDataJSON() as { url: string };
    asked.push({ url, authorization: req.headers().authorization });
    const res = answer(url);
    if (res.error) return route.fulfill({ status: res.status, headers: { ...cors, "Content-Type": "application/json" }, body: JSON.stringify({ error: res.error }) });
    return route.fulfill({ status: 200, headers: { ...cors, "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(res.name ?? "archivo") }, body: res.body });
  });
  return asked;
}

test("la fila de orígenes llega pintada del servidor, solo con lo que está disponible", async ({ request }) => {
  const html = await (await request.get("/es/unir-pdf")).text();
  const row = /<div class="sources-row"[^>]*>(.*?)<\/div>/s.exec(html)?.[1] ?? "";
  expect(row).toContain("Enlace");
  expect(row).toContain("Portapapeles");
  for (const cloud of ["Google Drive", "Dropbox", "OneDrive"]) expect(row).not.toContain(cloud);
  expect(await (await request.get("/en/merge-pdf")).text()).toMatch(/<div class="sources-row"[^>]*>.*?Link.*?Clipboard/s);
  // El conversor general también la tiene.
  expect(await (await request.get("/es/convertir-archivo")).text()).toContain('class="sources-row"');
});

test("un archivo desde un enlace entra en la herramienta con su nombre", async ({ page }) => {
  const bytes = await pdf();
  const asked = await mockImport(page, () => ({ status: 200, name: "Informe año 2026.pdf", body: bytes }));
  await page.goto("/es/unir-pdf");
  await waitHydrated(page, "main input[type=file]");
  const main = page.locator("main");
  await main.getByRole("button", { name: "Enlace", exact: true }).click();
  const field = main.getByLabel("Dirección del archivo");
  await expect(field).toBeFocused();
  // Una dirección a medias no sale de la página.
  await field.fill("informe");
  await main.getByRole("button", { name: "Añadir", exact: true }).click();
  await expect(main.getByRole("alert")).toHaveText("Escribe la dirección completa del archivo, por ejemplo https://ejemplo.com/informe.pdf.");
  expect(asked).toEqual([]);
  await field.fill("https://www.dropbox.com/s/abc/informe.pdf?dl=0");
  await field.press("Enter");
  await expect(main.getByText("Informe año 2026.pdf", { exact: true })).toBeVisible();
  expect(asked).toEqual([{ url: "https://www.dropbox.com/s/abc/informe.pdf?dl=0", authorization: "Bearer anon-e2e" }]);
  // El campo se recoge y queda listo para otro.
  await expect(field).toBeHidden();
  await main.getByRole("button", { name: "Enlace", exact: true }).click();
  await expect(field).toHaveValue("");
});

test("un enlace que no se puede descargar lo dice con el mensaje de la API y deja corregirlo", async ({ page }) => {
  const bytes = await pdf();
  const asked = await mockImport(page, (url) => url.includes("privado")
    ? { status: 422, error: { code: "URL_UNREACHABLE", message: "No se ha podido abrir esa dirección: comprueba que existe y que es pública." } }
    : url.includes("enorme")
      ? { status: 413, error: { code: "FILE_TOO_LARGE", message: "" } }
      : { status: 200, name: "bueno.pdf", body: bytes });
  await page.goto("/es/unir-pdf");
  await waitHydrated(page, "main input[type=file]");
  const main = page.locator("main");
  await main.getByRole("button", { name: "Enlace", exact: true }).click();
  const field = main.getByLabel("Dirección del archivo");
  await field.fill("https://ejemplo.org/privado.pdf");
  await field.press("Enter");
  await expect(main.getByRole("alert")).toHaveText("No se ha podido abrir esa dirección: comprueba que existe y que es pública.");
  await expect(field).toHaveValue("https://ejemplo.org/privado.pdf");
  // Sin mensaje de la API, el de la web para ese código.
  await field.fill("https://ejemplo.org/enorme.pdf");
  await field.press("Enter");
  await expect(main.getByRole("alert")).toHaveText("El archivo es demasiado grande para tu plan.");
  await field.fill("ejemplo.org/bueno.pdf");
  await field.press("Enter");
  await expect(main.getByText("bueno.pdf", { exact: true })).toBeVisible();
  await expect(main.getByRole("alert")).toHaveCount(0);
  expect(asked.map((a) => a.url)).toEqual(["https://ejemplo.org/privado.pdf", "https://ejemplo.org/enorme.pdf", "https://ejemplo.org/bueno.pdf"]);
});

test("portapapeles: una imagen copiada entra como archivo y un enlace copiado se descarga", async ({ page, context, browserName }) => {
  test.skip(browserName !== "chromium", "Solo Chromium deja dar el permiso del portapapeles a una prueba.");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const bytes = await pdf();
  const asked = await mockImport(page, () => ({ status: 200, name: "del-enlace.png", body: bytes }));
  await page.goto("/es/png-a-jpg");
  await waitHydrated(page, "main input[type=file]");
  const main = page.locator("main");
  // Nada que sirva: lo dice y recuerda Ctrl+V.
  await page.evaluate(() => navigator.clipboard.writeText("una nota cualquiera"));
  await main.getByRole("button", { name: "Portapapeles", exact: true }).click();
  await expect(main.getByRole("alert")).toContainText("En el portapapeles no hay ninguna imagen ni ningún enlace.");
  await page.evaluate(async () => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 8;
    canvas.getContext("2d")!.fillRect(0, 0, 8, 8);
    const blob = await new Promise<Blob>((resolve) => canvas.toBlob((b) => resolve(b!), "image/png"));
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
  });
  await main.getByRole("button", { name: "Portapapeles", exact: true }).click();
  await expect(main.getByText("portapapeles.png", { exact: true })).toBeVisible();
  await expect(main.getByRole("alert")).toHaveCount(0);
  await page.evaluate(() => navigator.clipboard.writeText("https://ejemplo.org/fotos/del-enlace.png"));
  await main.getByRole("button", { name: "Portapapeles", exact: true }).click();
  await expect(main.getByText("del-enlace.png", { exact: true })).toBeVisible();
  expect(asked.map((a) => a.url)).toEqual(["https://ejemplo.org/fotos/del-enlace.png"]);
});
