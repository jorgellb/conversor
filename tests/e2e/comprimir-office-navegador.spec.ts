// comprimir-office (D-464): en el navegador, la foto de una presentación se queda con los píxeles que se ven y nada se envía.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";
import { strFromU8, strToU8, unzipSync, zipSync } from "fflate";

import { decryptOffice, encryptOffice, officeStreams } from "../../packages/client-tools/src/officecrypto";
import { imageSize } from "../../packages/client-tools/src/sniff";
import { downloadFrom } from "./descargar";

const EMU = 914_400;

/** Una foto con ruido, que pesa, hecha por el navegador. */
async function photo(page: Page, type: "image/jpeg" | "image/png"): Promise<Uint8Array> {
  const data = await page.evaluate((mime) => {
    const canvas = document.createElement("canvas");
    Object.assign(canvas, { width: 1500, height: 1000 });
    const ctx = canvas.getContext("2d")!;
    const px = ctx.createImageData(1500, 1000);
    let seed = 5;
    for (let i = 0; i < px.data.length; i += 4) {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      const [x, y, n] = [(i / 4) % 1500, Math.floor(i / 6000), (seed >> 16) % 24];
      px.data.set([x / 8 + n, y / 5 + n, 90 + n, 255], i);
    }
    ctx.putImageData(px, 0, 0);
    return canvas.toDataURL(mime, 0.95).split(",")[1];
  }, type);
  return new Uint8Array(Buffer.from(data, "base64"));
}

test("una presentación con fotos baja de peso: menos píxeles, el PNG pasa a JPG y el texto no cambia", async ({
  page,
}) => {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && r.method() !== "HEAD") sent.push(r.url());
  });
  await page.goto("/es/comprimir-office");
  const pic = (id: string) =>
    `<p:pic><p:blipFill><a:blip r:embed="${id}"/></p:blipFill><p:spPr><a:xfrm><a:ext cx="${3 * EMU}" cy="${2 * EMU}"/></a:xfrm></p:spPr></p:pic>`;
  const slide = `<p:sld>${pic("r1")}${pic("r2")}<a:t>Ventas</a:t></p:sld>`;
  const deck = zipSync({
    "[Content_Types].xml": strToU8('<Types><Default Extension="png" ContentType="image/png"/></Types>'),
    "ppt/presentation.xml": strToU8(`<p:presentation><p:sldSz cx="${10 * EMU}" cy="${5 * EMU}"/></p:presentation>`),
    "ppt/slides/slide1.xml": strToU8(slide),
    "ppt/slides/_rels/slide1.xml.rels": strToU8(
      '<Relationships><Relationship Id="r1" Target="../media/a.jpeg"/><Relationship Id="r2" Target="../media/b.png"/></Relationships>',
    ),
    "ppt/media/a.jpeg": await photo(page, "image/jpeg"),
    "ppt/media/b.png": await photo(page, "image/png"),
  });
  await page.locator('input[type="file"]').setInputFiles({
    name: "ventas.pptx",
    mimeType: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    buffer: Buffer.from(deck),
  });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("ventas.pptx: 2 imágenes aligeradas; el texto y el diseño no han cambiado.")).toBeVisible(
    {
      timeout: 60_000,
    },
  );
  const file = await downloadFrom(page, page.getByRole("link", { name: /^Descargar/ }));
  expect(file.suggestedFilename()).toBe("ventas-comprimido.pptx");
  const bytes = readFileSync(await file.path());
  expect(bytes.length).toBeLessThan(deck.length / 10);
  const after = unzipSync(bytes);
  expect(imageSize(after["ppt/media/a.jpeg"])).toEqual({ width: 450, height: 300 });
  expect(imageSize(after["ppt/media/b.jpg"])).toEqual({ width: 450, height: 300 });
  expect(strFromU8(after["ppt/slides/_rels/slide1.xml.rels"])).toContain('Id="r2" Target="../media/b.jpg"');
  expect(strFromU8(after["ppt/slides/slide1.xml"])).toBe(slide);
  expect(sent).toEqual([]);
});

test("un documento con contraseña: se pide, y el resultado sigue abriéndose solo con ella", async ({ page }) => {
  const text = strToU8("<p>cuentas</p>".repeat(20_000));
  const book = zipSync({ "[Content_Types].xml": strToU8("<Types/>"), "xl/worksheets/sheet1.xml": text }, { level: 0 });
  await page.goto("/es/comprimir-office");
  await page.locator('input[type="file"]').setInputFiles({
    name: "cuentas.xlsx",
    mimeType: "",
    buffer: Buffer.from(encryptOffice(book, "secreta")),
  });
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await page.getByLabel("Contraseña de cuentas.xlsx").fill("secreta");
  await page.getByLabel("Contraseña de cuentas.xlsx").press("Enter");
  const file = await downloadFrom(page, page.getByRole("link", { name: /^Descargar/ }));
  const bytes = new Uint8Array(readFileSync(await file.path()));
  expect(bytes.length).toBeLessThan(20_000);
  expect(decryptOffice(officeStreams(bytes)!, "otra")).toBeNull();
  expect(unzipSync(decryptOffice(officeStreams(bytes)!, "secreta")!)["xl/worksheets/sheet1.xml"]).toEqual(text);
});
