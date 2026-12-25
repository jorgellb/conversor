// crear-zip (D-470): archivos y carpetas en un ZIP sin salir del navegador.
import { randomBytes } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";

import { expect, test } from "@playwright/test";
import { strFromU8, unzipSync } from "fflate";

import { downloadFrom } from "./descargar";

const CSV = "nombre;importe\n".repeat(20_000);

test("varios archivos: se quitan de la lista, se cambia el nombre y el ZIP lleva lo que queda", async ({ page }) => {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && r.method() !== "HEAD") sent.push(r.url());
  });
  await page.goto("/es/crear-zip");
  const noise = randomBytes(300_000);
  await page.locator("input[data-drop-anywhere]").setInputFiles([
    { name: "cuentas ñ.csv", mimeType: "text/csv", buffer: Buffer.from(CSV) },
    { name: "sobra.txt", mimeType: "text/plain", buffer: Buffer.from("x") },
    { name: "datos.bin", mimeType: "", buffer: noise },
    { name: ".DS_Store", mimeType: "", buffer: Buffer.from("x") },
  ]);
  await expect(page.getByText("Se ha dejado fuera 1 archivo oculto")).toBeVisible();
  await expect(page.getByRole("heading", { name: /^3 archivos, / })).toBeVisible();
  await page.getByRole("button", { name: "Quitar sobra.txt" }).click();
  await expect(page.getByRole("heading", { name: /^2 archivos, / })).toBeVisible();
  await page.getByLabel("Nombre del ZIP").fill("Trimestre 1/2026");
  await page.getByRole("button", { name: "Crear ZIP" }).click();
  await expect(page.getByText(/^Ocupa .*, un \d+ % menos que los archivos sueltos\.$/)).toBeVisible();
  const link = page.getByRole("link", { name: "Descargar el ZIP" });
  const file = await downloadFrom(page, link);
  expect(file.suggestedFilename()).toBe("Trimestre 1-2026.zip");
  const files = unzipSync(new Uint8Array(readFileSync(await file.path())));
  expect(Object.keys(files)).toEqual(["cuentas ñ.csv", "datos.bin"]);
  expect(strFromU8(files["cuentas ñ.csv"])).toBe(CSV);
  expect(Buffer.from(files["datos.bin"]).equals(noise)).toBe(true);
  expect(sent).toEqual([]);
  // Con la contraseña cambia el resultado: el de antes se quita.
  await page.getByLabel("Contraseña (opcional)").fill("secreta");
  await expect(link).toHaveCount(0);
  await page.getByRole("button", { name: "Crear ZIP" }).click();
  await expect(page.getByText("Para sacar los archivos hará falta la contraseña.")).toBeVisible();
  const locked = readFileSync(await (await downloadFrom(page, link)).path());
  expect([locked.readUInt16LE(6) & 1, locked.readUInt16LE(8)]).toEqual([1, 99]);
  expect(locked.includes("nombre;importe")).toBe(false);
});

test("una carpeta entera, elegida y arrastrada, con lo que lleva dentro", async ({ page }, info) => {
  const root = info.outputPath("Viaje a León");
  mkdirSync(`${root}/día 1`, { recursive: true });
  writeFileSync(`${root}/día 1/foto.txt`, "una");
  writeFileSync(`${root}/notas.txt`, "dos");
  await page.goto("/es/crear-zip");
  await page.locator("input[data-choose-folder]").setInputFiles(root);
  await expect(page.getByLabel("Nombre del ZIP")).toHaveValue("Viaje a León");
  await page.getByRole("button", { name: "Crear ZIP" }).click();
  const file = await downloadFrom(page, page.getByRole("link", { name: "Descargar el ZIP" }));
  const files = unzipSync(new Uint8Array(readFileSync(await file.path())));
  expect(Object.keys(files).toSorted()).toEqual(["Viaje a León/día 1/foto.txt", "Viaje a León/notas.txt"]);

  await page.getByRole("button", { name: "Quitar todos" }).click();
  await expect(page.locator("input[data-drop-anywhere]")).toBeFocused();
  // Soltar en cualquier punto de la página, no solo en el recuadro.
  await page.evaluate((csv) => {
    const data = new DataTransfer();
    data.items.add(new File([csv], "suelto.csv"));
    document
      .querySelector("footer")!
      .dispatchEvent(new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true }));
  }, CSV);
  await expect(page.getByLabel("Nombre del ZIP")).toHaveValue("suelto");
});

test("un archivo que ya no está: dice cuál, y sin él sale", async ({ page }) => {
  await page.goto("/en/create-zip");
  await page.evaluate(() => {
    const gone = new File(["x"], "gone.jpg");
    const data = new DataTransfer();
    data.items.add(gone);
    data.items.add(new File(["ok"], "stays.txt"));
    // El disco no se puede tocar desde aquí: el worker recibe un archivo que falla al leerse.
    const { Worker } = window;
    window.Worker = class extends Worker {
      postMessage(message: { sources: { path: string }[] }) {
        if (message.sources.some((s) => s.path === "gone.jpg"))
          this.dispatchEvent(new MessageEvent("message", { data: { unreadable: "gone.jpg" } }));
        else super.postMessage(message);
      }
    } as typeof Worker;
    document.body.dispatchEvent(new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true }));
  });
  await page.getByRole("button", { name: "Create ZIP" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "“gone.jpg” could not be read" })).toBeVisible();
  await page.getByRole("button", { name: "Remove gone.jpg" }).click();
  await page.getByRole("button", { name: "Create ZIP" }).click();
  const file = await downloadFrom(page, page.getByRole("link", { name: "Download the ZIP" }));
  expect(Object.keys(unzipSync(new Uint8Array(readFileSync(await file.path()))))).toEqual(["stays.txt"]);
});
