// Lo que se escribe, marca o elige antes de que cargue el JavaScript no se pierde (D-283). El código no llega hasta
// que la prueba lo suelta.
import { expect, test, type Page } from "@playwright/test";
import { PDFDocument } from "@cantoo/pdf-lib";

// En WebKit las peticiones que pasan por el service worker no llegan a `page.route`.
test.use({ serviceWorkers: "block" });

async function slow(page: Page, path: string): Promise<() => Promise<void>> {
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/_next/static/**/*.js", async (route) => {
    await gate;
    await route.continue().catch(() => {});
  });
  await page.goto(path, { waitUntil: "commit" });
  return async () => {
    release();
    await page.waitForLoadState("load");
  };
}

async function pdf(pages: number): Promise<Buffer> {
  const doc = await PDFDocument.create();
  for (let i = 0; i < pages; i += 1) doc.addPage([200, 200]);
  return Buffer.from(await doc.save());
}

test("entrar con la página a medio cargar: no se envía antes de tiempo ni con los campos vacíos", async ({ page }) => {
  let sent: unknown = null;
  await page.route("**/api/auth/sign-in/email", (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({
      status: 401,
      contentType: "application/json",
      body: JSON.stringify({ code: "INVALID_EMAIL_OR_PASSWORD" }),
    });
  });
  const release = await slow(page, "/es/entrar");
  await page.getByLabel("Correo electrónico").fill("ana@ejemplo.test");
  const password = page.getByLabel("Contraseña", { exact: true });
  await password.fill("una-contrasena-larga");
  await password.press("Enter");
  await expect(page).toHaveURL(/\/es\/entrar$/);
  await release();
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
  await expect.poll(() => sent).toMatchObject({ email: "ana@ejemplo.test", password: "una-contrasena-larga" });
});

test("contraseña nueva: lo escrito antes de cargar sigue en el campo y se envía", async ({ page }) => {
  let sent: unknown = null;
  await page.route("**/api/auth/reset-password**", (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: true }) });
  });
  const release = await slow(page, "/es/nueva-contrasena#abcDEF");
  await page.getByLabel("Contraseña nueva", { exact: true }).fill("otra-contrasena-larga");
  await release();
  await page.getByRole("button", { name: "Guardar la contraseña" }).click();
  await expect.poll(() => sent).toMatchObject({ newPassword: "otra-contrasena-larga", token: "abcDEF" });
});

test("una herramienta conserva el archivo (una vez) y las opciones puestos antes de cargar", async ({ page }) => {
  const release = await slow(page, "/es/jpg-a-png");
  const box = page.locator("main input[type=checkbox]").first();
  const before = await box.isChecked();
  await box.evaluate((el: HTMLInputElement) => {
    el.closest("details")?.setAttribute("open", "");
  });
  await box.setChecked(!before);
  await page
    .locator("main input[type=file]")
    .first()
    .setInputFiles({ name: "foto.jpg", mimeType: "image/jpeg", buffer: Buffer.from([0xff, 0xd8, 0xff, 0xd9]) });
  await release();
  await expect(page.locator("main").getByText("foto.jpg", { exact: true })).toBeVisible();
  await expect(box).toBeChecked({ checked: !before });
  // React y la página están de acuerdo: al volver a pulsar cambia de verdad.
  await box.setChecked(before);
  await expect(box).toBeChecked({ checked: before });
});

test("el editor abre el PDF elegido antes de cargar", async ({ page }) => {
  const release = await slow(page, "/es/marcadores-pdf");
  await page
    .locator("main input[type=file]")
    .first()
    .setInputFiles({ name: "tres.pdf", mimeType: "application/pdf", buffer: await pdf(3) });
  await release();
  await expect(page.locator("main canvas").first()).toBeVisible();
});

test("el buscador de la portada filtra con lo escrito antes de cargar", async ({ page }) => {
  const release = await slow(page, "/es");
  const search = page.locator("#buscar");
  await search.fill("comprimir pdf");
  await release();
  await expect(search).toHaveValue("comprimir pdf");
  await expect(page.locator("main a[href='/es/comprimir-pdf']:visible").first()).toBeVisible();
  await expect(page.locator("main a[href='/es/png-a-ico']:visible")).toHaveCount(0);
});

test("si falta el código de una vista (hay una web nueva desplegada), se recarga sola una vez y luego lo explica (D-305)", async ({
  page,
}) => {
  // escribir-pdf pinta la barra y la hoja vacía en el servidor, y el editor (TipTap) se pide con import() al quedar
  // ociosa la página: su código no viene en el HTML. Se deja pasar lo que trae el HTML y se corta lo demás, como cuando
  // la página abierta es de la versión anterior.
  const path = "/es/escribir-pdf";
  const html = await (await page.request.get(path)).text();
  const initial = new Set([...html.matchAll(/(?:src|href)="(\/_next\/static\/chunks\/[^"]+)"/g)].map((m) => m[1]));
  await page.route("**/_next/static/chunks/**", (route) =>
    initial.has(new URL(route.request().url()).pathname) ? route.continue() : route.abort(),
  );
  let loads = 0;
  page.on("load", () => {
    loads += 1;
  });
  await page.goto(path);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Hay una versión nueva de la web");
  await expect.poll(() => loads).toBe(2);
  await expect(page.getByRole("button", { name: "Volver a cargar" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Ir al inicio" })).toHaveAttribute("href", "/es");
  await expect(page.getByRole("link", { name: "cuéntanoslo" })).toHaveAttribute("href", "/es/contacto");
  // Tras recargar sola una vez no hay bucle: se queda explicándolo.
  await page.waitForTimeout(1000);
  expect(loads).toBe(2);
});
