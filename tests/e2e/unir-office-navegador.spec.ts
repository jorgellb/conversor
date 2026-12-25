// unir-excel (D-477): las opciones de la tabla solo salen al elegirla, y el servidor recibe los libros en el orden de la lista.
import { expect, test } from "@playwright/test";

import { mockServer } from "./resultado-simulado";

test("unir Excel en una sola tabla: se eligen las hojas y el orden, y eso es lo que se envía", async ({
  page,
  browserName,
}) => {
  // El WebKit de Playwright corta las subidas simuladas si van varias a la vez; con un servidor de verdad salen bien.
  test.skip(browserName === "webkit", "varias subidas simuladas a la vez");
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
