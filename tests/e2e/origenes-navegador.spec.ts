import { expect, test, type Page, type Route } from "@playwright/test";
import { PDFDocument } from "@cantoo/pdf-lib";

import { waitHydrated } from "./hidratado";

// D-298: además del propio equipo, el archivo puede llegar de un enlace (lo descarga la API, aquí simulada; sus reglas las
// prueba pytest en tests/test_importar_enlace.py) o del portapapeles. Google Drive, Dropbox y OneDrive solo salen con su
// flag y sus claves, que esta web de pruebas no tiene. D-299: la misma fila está en los editores y visores, comprueba
// el formato de lo que trae y recoge lo que se pega con Ctrl+V.
const WEB = process.env.WEB_URL ?? "http://127.0.0.1:3100",
  API = "http://127.0.0.1:8100";
const cors = {
  "Access-Control-Allow-Origin": WEB,
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept-Language",
  "Access-Control-Expose-Headers": "X-File-Name, Retry-After, X-Request-ID",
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
async function mockImport(
  page: Page,
  answer: (url: string) => { status: number; name?: string; body?: Buffer; error?: { code: string; message: string } },
) {
  const asked: { url: string; authorization: string | undefined }[] = [];
  await page.addInitScript(() =>
    window.localStorage.setItem(
      "conversor:anon",
      JSON.stringify({ token: "anon-e2e", until: Date.now() + 86_400_000 }),
    ),
  );
  await page.route(`${API}/v1/import/url`, (route: Route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    const { url } = req.postDataJSON() as { url: string };
    asked.push({ url, authorization: req.headers().authorization });
    const res = answer(url);
    if (res.error)
      return route.fulfill({
        status: res.status,
        headers: { ...cors, "Content-Type": "application/json" },
        body: JSON.stringify({ error: res.error }),
      });
    return route.fulfill({
      status: 200,
      headers: {
        ...cors,
        "Content-Type": "application/octet-stream",
        "X-File-Name": encodeURIComponent(res.name ?? "archivo"),
      },
      body: res.body,
    });
  });
  return asked;
}

test("la fila de orígenes llega pintada del servidor, solo con lo que está disponible", async ({ request }) => {
  const html = await (await request.get("/es/unir-pdf")).text();
  const row = /<div class="sources-row"[^>]*>(.*?)<\/div>/s.exec(html)?.[1] ?? "";
  expect(row).toContain("Enlace");
  expect(row).toContain("Portapapeles");
  for (const cloud of ["Google Drive", "Dropbox", "OneDrive"]) expect(row).not.toContain(cloud);
  expect(await (await request.get("/en/merge-pdf")).text()).toMatch(
    /<div class="sources-row"[^>]*>.*?Link.*?Clipboard/s,
  );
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
  await expect(main.getByRole("alert")).toHaveText(
    "Escribe la dirección completa del archivo, por ejemplo https://ejemplo.com/informe.pdf.",
  );
  expect(asked).toEqual([]);
  await field.fill("https://www.dropbox.com/s/abc/informe.pdf?dl=0");
  await field.press("Enter");
  await expect(main.getByText("Informe año 2026.pdf", { exact: true })).toBeVisible();
  expect(asked).toEqual([{ url: "https://www.dropbox.com/s/abc/informe.pdf?dl=0", authorization: "Bearer anon-e2e" }]);
  // El campo se recoge y queda listo para otro; el foco, en «Enlace» (antes se perdía al desactivarse el campo).
  await expect(field).toBeHidden();
  await expect(main.getByRole("button", { name: "Enlace", exact: true })).toBeFocused();
  await main.getByRole("button", { name: "Enlace", exact: true }).click();
  await expect(field).toHaveValue("");
});

test("un enlace que no se puede descargar lo dice con el mensaje de la API y deja corregirlo", async ({ page }) => {
  const bytes = await pdf();
  const asked = await mockImport(page, (url) =>
    url.includes("privado")
      ? {
          status: 422,
          error: {
            code: "URL_UNREACHABLE",
            message: "No se ha podido abrir esa dirección: comprueba que existe y que es pública.",
          },
        }
      : url.includes("enorme")
        ? { status: 413, error: { code: "FILE_TOO_LARGE", message: "" } }
        : { status: 200, name: "bueno.pdf", body: bytes },
  );
  await page.goto("/es/unir-pdf");
  await waitHydrated(page, "main input[type=file]");
  const main = page.locator("main");
  await main.getByRole("button", { name: "Enlace", exact: true }).click();
  const field = main.getByLabel("Dirección del archivo");
  await field.fill("https://ejemplo.org/privado.pdf");
  await field.press("Enter");
  await expect(main.getByRole("alert")).toHaveText(
    "No se ha podido abrir esa dirección: comprueba que existe y que es pública.",
  );
  await expect(field).toHaveValue("https://ejemplo.org/privado.pdf");
  // El foco vuelve al campo para corregirlo.
  await expect(field).toBeFocused();
  // Sin mensaje de la API, el de la web para ese código.
  await field.fill("https://ejemplo.org/enorme.pdf");
  await field.press("Enter");
  await expect(main.getByRole("alert")).toHaveText("El archivo es demasiado grande para tu plan.");
  await field.fill("ejemplo.org/bueno.pdf");
  await field.press("Enter");
  await expect(main.getByText("bueno.pdf", { exact: true })).toBeVisible();
  await expect(main.getByRole("alert")).toHaveCount(0);
  expect(asked.map((a) => a.url)).toEqual([
    "https://ejemplo.org/privado.pdf",
    "https://ejemplo.org/enorme.pdf",
    "https://ejemplo.org/bueno.pdf",
  ]);
});

test("portapapeles: una imagen copiada entra como archivo y un enlace copiado se descarga", async ({
  page,
  context,
  browserName,
}) => {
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

/** Ctrl+V con un archivo o un texto copiados, sin pasar por el portapapeles del sistema. */
async function paste(
  page: Page,
  what: { file?: { name: string; bytes: Buffer; type?: string }; text?: string; html?: string },
  target = "body",
) {
  await page.evaluate(
    ({ what, target }) => {
      const data = new DataTransfer();
      if (what.file)
        data.items.add(new File([new Uint8Array(what.file.bytes)], what.file.name, { type: what.file.type ?? "" }));
      if (what.text) data.setData("text/plain", what.text);
      if (what.html) data.setData("text/html", what.html);
      // Firefox no acepta `clipboardData` al crear el evento: se le pone después.
      const event = new ClipboardEvent("paste", { bubbles: true, cancelable: true });
      Object.defineProperty(event, "clipboardData", { value: data });
      document.querySelector(target)!.dispatchEvent(event);
    },
    {
      what: { ...what, file: what.file && { ...what.file, bytes: [...what.file.bytes] as unknown as Buffer } },
      target,
    },
  );
}

test("los editores y visores llevan la misma fila mientras esperan su archivo", async ({ request }) => {
  const slugs = [
    "editar-pdf",
    "rellenar-pdf",
    "crear-formulario-pdf",
    "lector-pdf",
    "marcadores-pdf",
    "buscar-en-pdf",
    "copiar-de-pdf",
    "montar-pdf",
    "comparar-pdf",
    "escaner-pdf",
    "conversor-pdf",
  ];
  for (const slug of slugs) {
    const html = await (await request.get(`/es/${slug}`)).text();
    expect(html, slug).toMatch(/<div class="sources-row"[^>]*>.*?Enlace.*?Portapapeles/s);
  }
});

test("editar-pdf abre el PDF de un enlace, y uno que no es PDF se queda en el campo con su aviso", async ({ page }) => {
  const bytes = await pdf();
  const asked = await mockImport(page, (url) =>
    url.endsWith(".png")
      ? { status: 200, name: "foto.png", body: bytes }
      : { status: 200, name: "contrato.pdf", body: bytes },
  );
  await page.goto("/es/editar-pdf");
  await waitHydrated(page, "main input[type=file]");
  const main = page.locator("main");
  await main.getByRole("button", { name: "Enlace", exact: true }).click();
  const field = main.getByLabel("Dirección del archivo");
  await field.fill("https://ejemplo.org/foto.png");
  await field.press("Enter");
  await expect(main.getByRole("alert")).toHaveText("No se admite: foto.png. Formatos admitidos: PDF.");
  await expect(field).toHaveValue("https://ejemplo.org/foto.png");
  await field.fill("https://ejemplo.org/contrato.pdf");
  await field.press("Enter");
  // El lienzo del editor con la página del PDF: ya no hay recuadro ni fila.
  await expect(page.locator("svg.touch-none[viewBox]").first()).toBeVisible();
  await expect(main.locator("[data-file-sources]")).toHaveCount(0);
  expect(asked.map((a) => a.url)).toEqual(["https://ejemplo.org/foto.png", "https://ejemplo.org/contrato.pdf"]);
});

test("Ctrl+V: el archivo pegado entra, el que no vale se explica y un enlace pegado fuera de un campo se descarga", async ({
  page,
}) => {
  const bytes = await pdf();
  const asked = await mockImport(page, () => ({ status: 200, name: "del-enlace.pdf", body: bytes }));
  await page.goto("/es/unir-pdf");
  await waitHydrated(page, "main input[type=file]");
  const main = page.locator("main");
  await paste(page, { file: { name: "pegado.pdf", bytes, type: "application/pdf" } });
  await expect(main.getByText("pegado.pdf", { exact: true })).toBeVisible();
  await paste(page, { file: { name: "captura.png", bytes, type: "image/png" } });
  await expect(main.getByRole("alert")).toHaveText("No se admite: captura.png. Formatos admitidos: PDF.");
  await paste(page, { text: "https://ejemplo.org/del-enlace.pdf" });
  await expect(main.getByText("del-enlace.pdf", { exact: true })).toBeVisible();
  await expect(main.getByRole("alert")).toHaveCount(0);
  expect(asked.map((a) => a.url)).toEqual(["https://ejemplo.org/del-enlace.pdf"]);
  // En un campo de texto manda el campo: ni el enlace se descarga ni la imagen que acompaña al texto copiado entra.
  await main.getByRole("button", { name: "Enlace", exact: true }).click();
  await paste(page, { text: "https://ejemplo.org/otro.pdf" }, "main [data-file-sources] input[type=url]");
  await paste(
    page,
    { file: { name: "imagen.pdf", bytes }, text: "un párrafo", html: "<p>un párrafo</p>" },
    "main [data-file-sources] input[type=url]",
  );
  await expect(main.getByText("imagen.pdf", { exact: true })).toHaveCount(0);
  expect(asked).toHaveLength(1);
});

test("donde solo valen PDF, una imagen copiada no entra: el botón busca un enlace y, si no lo hay, lo dice", async ({
  page,
  context,
  browserName,
}) => {
  test.skip(browserName !== "chromium", "Solo Chromium deja dar el permiso del portapapeles a una prueba.");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/es/marcadores-pdf");
  await waitHydrated(page, "main input[type=file]");
  const main = page.locator("main");
  await page.evaluate(async () => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 8;
    const blob = await new Promise<Blob>((resolve) => canvas.toBlob((b) => resolve(b!), "image/png"));
    await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
  });
  await main.getByRole("button", { name: "Portapapeles", exact: true }).click();
  await expect(main.getByRole("alert")).toHaveText(
    "En el portapapeles no hay ningún enlace. Para pegar un archivo copiado, pulsa Ctrl+V (⌘V en Mac).",
  );
});
