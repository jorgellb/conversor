// Vista previa en vivo de las imágenes (D-319): original y resultado para comparar, lo que pesa cada uno y sus medidas,
// rehecho al cambiar las opciones y sin enviar nada.
import { expect, test, type Locator, type Page } from "@playwright/test";

import { expectStill, settled, watchSpots } from "./quieto";

/** Una foto «difícil» (degradado con ruido) de 640 × 480 en JPEG de calidad 95, hecha en el propio navegador. */
async function noisyJpeg(page: Page): Promise<Buffer> {
  const bytes = await page.evaluate(async () => {
    const c = document.createElement("canvas");
    c.width = 640;
    c.height = 480;
    const ctx = c.getContext("2d")!;
    const img = ctx.createImageData(640, 480);
    for (let i = 0; i < img.data.length; i += 4) {
      const p = i / 4,
        x = p % 640,
        y = Math.floor(p / 640);
      img.data[i] = (x * 0.35 + Math.random() * 60) | 0;
      img.data[i + 1] = (y * 0.45 + Math.random() * 60) | 0;
      img.data[i + 2] = ((x + y) * 0.2 + Math.random() * 60) | 0;
      img.data[i + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
    const blob = await new Promise<Blob>((resolve) => c.toBlob((b) => resolve(b!), "image/jpeg", 0.95));
    return [...new Uint8Array(await blob.arrayBuffer())];
  });
  return Buffer.from(bytes);
}

function watchUploads(page: Page): string[] {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && r.method() !== "HEAD") sent.push(`${r.method()} ${r.url()}`);
  });
  return sent;
}

const ready = (preview: Locator) => expect(preview).toHaveAttribute("data-live-preview", "ready", { timeout: 30_000 });
const afterBytes = async (preview: Locator) => Number(await preview.getAttribute("data-after-bytes"));

test("comprimir imagen: peso y medidas, más ligera al bajar la calidad, barra para comparar y tamaño real", async ({
  page,
}) => {
  const sent = watchUploads(page);
  await page.goto("/es/comprimir-imagen");
  const photo = await noisyJpeg(page);
  await page.locator('input[type="file"]').setInputFiles({ name: "foto.jpg", mimeType: "image/jpeg", buffer: photo });
  const preview = page.locator(".live-image");
  await ready(preview);
  await expect(preview.locator(".live-image-stats")).toContainText("Antes:");
  await expect(preview.locator(".live-image-stats")).toContainText("Después:");
  await expect(preview.locator(".live-image-stats")).toContainText("640 × 480 px");
  await expect(preview.locator(".live-image-stats")).toContainText("% menos");
  const at75 = await afterBytes(preview);
  expect(at75).toBeLessThan(photo.length);

  await page.getByLabel("Calidad (%)").fill("20");
  await expect.poll(() => afterBytes(preview), { timeout: 30_000 }).toBeLessThan(at75);
  await ready(preview);

  // La barra: con el teclado, la parte del resultado empieza más a la izquierda.
  const slider = preview.getByRole("slider", { name: "Comparar: original a la izquierda, resultado a la derecha" });
  await slider.focus();
  for (let i = 0; i < 10; i++) await page.keyboard.press("ArrowLeft");
  await expect(slider).toHaveValue("40");
  expect(
    await preview
      .getByRole("img", { name: "Resultado con estas opciones" })
      .evaluate((el) => (el as HTMLElement).style.clipPath),
  ).toContain("40%");

  const actual = preview.getByRole("button", { name: "Tamaño real" });
  await actual.click();
  await expect(actual).toHaveAttribute("aria-pressed", "true");
  expect(await preview.locator(".live-image-after").evaluate((el) => getComputedStyle(el).objectFit)).toBe("none");
  expect(sent).toEqual([]);
});

test("«Empezar» no se mueve mientras llega la vista previa, en escritorio y en el móvil", async ({ page }) => {
  // Antes el recuadro aparecía al llegar su código y crecía al llegar la imagen: el botón bajaba entre el mousedown y el
  // mouseup de un clic, que se perdía (tiff-a-jpg en WebKit, 1 de cada 20).
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/es/comprimir-imagen");
    await page
      .locator('input[type="file"]')
      .setInputFiles({ name: "foto.jpg", mimeType: "image/jpeg", buffer: await noisyJpeg(page) });
    const start = page.getByRole("button", { name: "Empezar", exact: true });
    await expect(start).toBeEnabled();
    await expect(page.locator(".live-image")).toBeAttached();
    const top = async () => Math.round((await start.boundingBox())!.y);
    const before = await top();
    await ready(page.locator(".live-image"));
    await expect(page.locator(".live-image-stats")).toContainText("Después:");
    expect(await top(), `${width} px`).toBe(before);
  }
});

test("redimensionar imagen: las medidas del resultado siguen al porcentaje", async ({ page }) => {
  await page.goto("/es/redimensionar-imagen");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "foto.jpg", mimeType: "image/jpeg", buffer: await noisyJpeg(page) });
  const preview = page.locator(".live-image");
  await ready(preview);
  await expect(preview.locator(".live-image-stats")).toContainText("Después:");
  await expect(preview.locator(".live-image-stats")).toContainText("320 × 240 px");
  await page.getByLabel("Porcentaje").fill("25");
  await expect(preview.locator(".live-image-stats")).toContainText("160 × 120 px", { timeout: 30_000 });
});

test("un formato que el navegador no pinta (TIFF) dice lo que pesará igualmente", async ({ page, browserName }) => {
  test.skip(browserName === "webkit", "Safari sí pinta TIFF");
  await page.goto("/es/convertir-imagen");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "foto.jpg", mimeType: "image/jpeg", buffer: await noisyJpeg(page) });
  await page.getByLabel("Convertir a").selectOption("tiff");
  const preview = page.locator(".live-image");
  await expect(preview).toContainText("Este formato no se puede enseñar en el navegador, pero esto es lo que pesará.", {
    timeout: 30_000,
  });
  await expect(preview.locator(".live-image-stats")).toContainText("Después:");
  await expect(preview.getByRole("button", { name: "Tamaño real" })).toHaveCount(0);
});

test("con una imagen de más de 15 MB no se rehace con cada cambio: lo dice, sin mover «Empezar»", async ({ page }) => {
  await watchSpots(page, "button:enabled");
  await page.goto("/es/comprimir-imagen");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "enorme.jpg", mimeType: "image/jpeg", buffer: Buffer.alloc(16 * 1024 * 1024, 1) });
  await expect(page.getByText("Sin vista previa: la imagen pesa más de 15 MB.")).toBeVisible();
  await settled(page);
  await expect(page.locator(".live-image")).toHaveCount(0);
  await expectStill(page, ["Empezar"], "imagen grande");
});

test("en inglés", async ({ page }) => {
  await page.goto("/en/compress-image");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "photo.jpg", mimeType: "image/jpeg", buffer: await noisyJpeg(page) });
  const preview = page.locator(".live-image");
  await ready(preview);
  await expect(preview).toContainText("Slide across the image to compare the original (left) with the result (right).");
  await expect(preview.locator(".live-image-stats")).toContainText("% smaller");
});
