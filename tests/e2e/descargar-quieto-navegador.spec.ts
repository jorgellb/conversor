// «Descargar» no se mueve desde que se ve hasta que la vista previa del resultado ha llegado o ha fallado (D-314).
import { PDFDocument } from "@cantoo/pdf-lib";
import { expect, test, type Page } from "@playwright/test";

import { expectStill, settled, watchSpots } from "./quieto";
import { fakeShare, loaded, mockServer, pdf, PNG, signedIn, wav, type Output } from "./resultado-simulado";

// En WebKit las peticiones del service worker no pasan por page.route: sin él, todas van por la simulación.
test.use({ serviceWorkers: "block" });

/** Lo que tarda cada descarga simulada: el botón ya está pintado cuando llega la vista previa. */
const SLOW_MS = 300;

async function run(page: Page, width: number) {
  await page.setViewportSize({ width, height: 844 });
  await page.goto("/es/quitar-fondo");
  await page.locator('input[type="file"]').setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: PNG });
  await page.getByRole("button", { name: "Empezar" }).click();
}

async function locked(): Promise<Buffer> {
  const doc = await PDFDocument.create();
  doc.addPage([400, 500]);
  doc.encrypt({ userPassword: "secreta", ownerPassword: "otra", permissions: {} });
  return Buffer.from(await doc.save());
}

const text = Buffer.from(Array.from({ length: 60 }, (_, i) => `Línea ${i + 1} del texto extraído`).join("\n"));
const pdfOf = async (name: string, pages: number) => ({ name, body: await pdf(pages), type: "application/pdf" });
const png = (name: string) => ({ name, body: PNG, type: "image/png" });

/** Cada caso: lo que sale y cómo se sabe que su vista previa ha terminado. */
const CASES: [string, () => Promise<Output[]>, (page: Page) => Promise<void>][] = [
  [
    "un PDF",
    async () => [await pdfOf("informe.pdf", 3)],
    (page) => expect(page.locator('[data-preview="pdf"] canvas[data-rendered="1"]')).toBeVisible({ timeout: 30_000 }),
  ],
  ["una imagen", async () => [png("foto.png")], (page) => loaded(page.locator('[data-preview="image"] img'))],
  [
    "un texto",
    async () => [{ name: "texto.txt", body: text, type: "text/plain" }],
    (page) => expect(page.getByLabel("Principio de texto.txt")).toBeVisible(),
  ],
  [
    "un audio",
    async () => [{ name: "cancion.wav", body: wav(), type: "audio/wav" }],
    (page) => expect(page.getByLabel("Escuchar cancion.wav")).toBeVisible(),
  ],
  [
    "un PDF con contraseña",
    async () => [{ name: "cerrado.pdf", body: await locked(), type: "application/pdf" }],
    (page) => expect(page.locator(".result-file")).toContainText("Protegido con contraseña"),
  ],
  [
    "un PDF que no se abre",
    async () => [{ name: "roto.pdf", body: Buffer.from("esto no es un PDF"), type: "application/pdf" }],
    (page) => expect(page.locator(".result-file")).toContainText("No se puede enseñar aquí"),
  ],
  [
    "varios archivos",
    async () => [
      await pdfOf("informe.pdf", 12),
      png("foto.png"),
      { name: "texto.txt", body: text, type: "text/plain" },
      { name: "roto.pdf", body: Buffer.from("esto no es un PDF"), type: "application/pdf" },
      png("otra.png"),
      { name: "todo.zip", body: Buffer.from("PK"), type: "application/zip" },
    ],
    async (page) => {
      await expect(page.locator('[data-preview="pdf"] canvas[data-rendered="1"]')).toBeVisible({ timeout: 30_000 });
      await loaded(page.locator('[data-preview="image"] img').first());
      await expect(page.getByLabel("Principio de texto.txt")).toBeVisible();
    },
  ],
];

for (const [name, outputs, finished] of CASES)
  test(`«Descargar» no se mueve: ${name}`, async ({ page }) => {
    const files = await outputs();
    const names = files.map((f) => f.name);
    await watchSpots(page, ".result-file a[download]");
    // «Compartir» y, con cuenta, «Enviar por correo»: lo que también podría llegar tarde a cada fila.
    await fakeShare(page);
    await signedIn(page);
    await mockServer(page, "quitar-fondo", files, SLOW_MS);
    for (const width of [390, 1280]) {
      await run(page, width);
      await settled(page);
      await expectStill(page, names, `${width} px`);
      await finished(page);
      await expectStill(page, names, `${width} px, al final`);
    }
  });

test("si el código de la vista previa no llega, el recuadro lo dice y «Descargar» sigue en su sitio", async ({
  page,
}) => {
  await watchSpots(page, ".result-file a[download]");
  await mockServer(page, "quitar-fondo", [png("foto.png")]);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/es/quitar-fondo");
  await page.locator('input[type="file"]').setInputFiles({ name: "foto.png", mimeType: "image/png", buffer: PNG });
  // Con la tarea ya creada, el código que falta es el de lo que sale con el resultado; se reintenta una vez
  // (lib/lazy-load.ts).
  let created = false;
  page.on("request", (r) => (created ||= r.method() === "POST" && new URL(r.url()).pathname === "/v1/jobs"));
  await page.route("**/_next/static/chunks/**", (route) => (created ? route.abort() : route.continue()));
  await page.getByRole("button", { name: "Empezar" }).click();
  const preview = page.locator('[data-preview="image"]');
  await expect(preview).toContainText("No se puede enseñar aquí. Descárgalo para abrirlo.", { timeout: 15_000 });
  await expectStill(page, ["foto.png"], "sin el código");
});

test("proteger-pdf: ya se sabe que el PDF sale con contraseña y no se descarga para probar", async ({ page }) => {
  const { requests } = await mockServer(page, "proteger-pdf", [
    { name: "contrato-protegido.pdf", body: await locked(), type: "application/pdf" },
  ]);
  await page.goto("/es/proteger-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "contrato.pdf", mimeType: "application/pdf", buffer: await pdf(1) });
  await page.getByLabel("Contraseña para abrir").fill("secreta");
  await page.getByRole("button", { name: "Empezar" }).click();
  await expect(page.locator('[data-preview="locked"]')).toContainText(
    "Protegido con contraseña: descárgalo y ábrelo con ella.",
  );
  await settled(page);
  expect(requests).toEqual([]);
});

test("la línea «Enviar por correo» dice a quién al abrirla", async ({ page }) => {
  await signedIn(page);
  await mockServer(page, "quitar-fondo", [png("foto.png"), png("otra.png")]);
  await run(page, 1280);
  const mail = page.locator(".result-file").first().getByRole("group");
  await mail.getByText("Enviar por correo").click();
  await expect(mail).toContainText("Se enviará a ana@ejemplo.test.");
  await expect(mail.getByRole("button", { name: "Enviar" })).toBeEnabled();
});
