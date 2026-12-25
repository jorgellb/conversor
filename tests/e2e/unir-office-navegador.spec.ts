// unir-excel, dividir-excel, dividir-word y dividir-powerpoint. En «Unir Excel» (D-477), las opciones de la tabla solo salen al elegirla, y el servidor recibe los libros en el orden de la lista.
import { expect, test } from "@playwright/test";

import { mockServer } from "./resultado-simulado";

test.use({ serviceWorkers: "block" }); // si controla la página, en WebKit las peticiones no pasan por la simulación

test("unir Excel en una sola tabla: se eligen las hojas y el orden, y eso es lo que se envía", async ({ page }) => {
  await mockServer(page, "unir-excel", [
    { name: "libros-unidos.xlsx", body: Buffer.from("PK"), type: "application/zip" },
  ]);
  const uploads: string[] = [];
  let job: { tool?: string; options?: Record<string, unknown> } = {};
  page.on("request", (r) => {
    const meta = r.method() === "POST" ? r.headers()["upload-metadata"] : undefined;
    const name = meta && /filename ([\w+/=]+)/.exec(meta)?.[1];
    if (name) uploads.push(Buffer.from(name, "base64").toString());
    if (r.method() === "POST" && r.url().endsWith("/v1/jobs")) job = r.postDataJSON();
  });
  await page.goto("/es/unir-excel");
  const book = (name: string) => ({ name, mimeType: "", buffer: Buffer.from("PK\u0003\u0004".padEnd(600, "x")) });
  await page.locator('input[type="file"]').setInputFiles([book("febrero.xlsx"), book("enero.xls"), book("marzo.csv")]);
  await expect(page.locator(".file-row")).toHaveCount(3);
  await page.getByRole("button", { name: "Ordenar por nombre" }).click();
  await expect(page.locator(".file-row-name").first()).toHaveText("enero.xls");

  await expect(page.getByLabel("De cada libro")).toHaveCount(0);
  await page.getByLabel("Cómo unirlos").selectOption({ label: "Todas las filas en una sola tabla" });
  await page.getByLabel("De cada libro").selectOption({ label: "Todas las hojas" });
  await page.getByLabel("Añadir una columna con el archivo de cada fila").uncheck();
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByRole("link", { name: /^Descargar/ })).toBeVisible();
  expect(uploads).toEqual(["enero.xls", "febrero.xlsx", "marzo.csv"]);
  expect(job.tool).toBe("unir-excel");
  expect(job.options).toEqual({ resultado: "tabla", hojas: "todas", encabezado: true, origen: false });
});

// dividir-excel (D-484): cada manera de dividir enseña solo lo suyo.
test("dividir Excel por una columna: se pide su título, y eso es lo que se envía", async ({ page }) => {
  await mockServer(page, "dividir-excel", [
    { name: "pedidos-Cádiz.xlsx", body: Buffer.from("PK"), type: "application/zip" },
    { name: "pedidos-Lugo.xlsx", body: Buffer.from("PK"), type: "application/zip" },
    { name: "pedidos-dividido.zip", body: Buffer.from("PK"), type: "application/zip" },
  ]);
  let job: { tool?: string; options?: Record<string, unknown> } = {};
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/v1/jobs")) job = r.postDataJSON();
  });
  await page.goto("/es/dividir-excel");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "pedidos.xlsx", mimeType: "", buffer: Buffer.from("PK\u0003\u0004".padEnd(600, "x")) });
  const how = page.getByLabel("Dividir", { exact: true });
  const column = page.getByLabel("Columna (su título o su letra)");
  const headings = page.getByLabel("La primera fila son los títulos: repetirla en cada archivo");
  await expect(how).toBeVisible();
  await expect(column).toHaveCount(0);
  await expect(headings).toHaveCount(0);
  await how.selectOption({ label: "Las filas de una hoja, cada cierto número" });
  await expect(page.getByLabel("Filas en cada archivo")).toHaveValue("1000");
  await how.selectOption({ label: "Un archivo por cada valor de una columna" });
  await expect(page.getByLabel("Filas en cada archivo")).toHaveCount(0);
  await expect(headings).toBeChecked();
  await column.fill("Provincia");
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByRole("link", { name: /^Descargar/ }).first()).toBeVisible();
  expect(job.tool).toBe("dividir-excel");
  expect(job.options).toMatchObject({ modo: "columna", columna: "Provincia", encabezado: true });
});

// dividir-word (D-486) y dividir-powerpoint (D-485).
for (const { slug, file, first, chosen, own, places, options } of [
  {
    slug: "dividir-word",
    file: "informe.docx",
    first: "Páginas en cada archivo",
    chosen: "Las páginas que yo diga",
    own: "Páginas de cada archivo (1-5, 6-12, 13-)",
    places: "1-2, 5-",
    options: { modo: "rangos", rangos: "1-2, 5-" },
  },
  {
    slug: "dividir-powerpoint",
    file: "charla.pptx",
    first: null,
    chosen: "Cada cierto número de diapositivas",
    own: "Diapositivas en cada archivo",
    places: "4",
    options: { modo: "cada", diapositivas: 4 },
  },
])
  test(`${slug}: cada manera de dividir enseña solo lo suyo, y eso es lo que se envía`, async ({ page }) => {
    await mockServer(page, slug, [
      { name: "parte-1.docx", body: Buffer.from("PK"), type: "application/zip" },
      { name: "partes.zip", body: Buffer.from("PK"), type: "application/zip" },
    ]);
    let job: { tool?: string; options?: Record<string, unknown> } = {};
    page.on("request", (r) => {
      if (r.method() === "POST" && r.url().endsWith("/v1/jobs")) job = r.postDataJSON();
    });
    await page.goto(`/es/${slug}`);
    await page
      .locator('input[type="file"]')
      .setInputFiles({ name: file, mimeType: "", buffer: Buffer.from("PK\u0003\u0004".padEnd(600, "x")) });
    const how = page.getByLabel("Dividir", { exact: true });
    await expect(how).toBeVisible();
    if (first) await expect(page.getByLabel(first)).toHaveValue("1");
    await expect(page.getByLabel(own)).toHaveCount(0);
    await how.selectOption({ label: chosen });
    if (first) await expect(page.getByLabel(first)).toHaveCount(0);
    await page.getByLabel(own).fill(places);
    await page.getByRole("button", { name: "Empezar", exact: true }).click();
    await expect(page.getByRole("link", { name: /^Descargar/ }).first()).toBeVisible();
    expect(job.tool).toBe(slug);
    expect(job.options).toMatchObject(options);
  });
