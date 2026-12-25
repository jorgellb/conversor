// desbloquear-office y proteger-office (D-467, D-468): la contraseña se pone y se quita en el navegador, y no sale de él.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";
import { strFromU8, strToU8, unzipSync, zipSync } from "fflate";

import { decryptOffice, encryptOffice, officeStreams } from "../../packages/client-tools/src/officecrypto";
import { downloadFrom } from "./descargar";

const SHEET = '<worksheet><sheetData/><sheetProtection password="CC1A" sheet="1"/></worksheet>';
const BOOK = zipSync({ "[Content_Types].xml": strToU8("<Types/>"), "xl/worksheets/sheet1.xml": strToU8(SHEET) });

function watch(page: Page): string[] {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && r.method() !== "HEAD") sent.push(r.url());
  });
  return sent;
}
const upload = (page: Page, name: string, bytes: Uint8Array) =>
  page.locator('input[type="file"]').setInputFiles({ name, mimeType: "", buffer: Buffer.from(bytes) });

test("quitar la contraseña: se pide la de cada archivo, se dice si no es y sale desprotegido", async ({ page }) => {
  const sent = watch(page);
  await page.goto("/es/desbloquear-office");
  await upload(page, "nóminas.xlsx", encryptOffice(BOOK, "clave ñ 1"));
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("El archivo está protegido con contraseña.")).toBeVisible();
  const field = page.getByLabel("Contraseña de nóminas.xlsx");
  await field.fill("otra");
  await field.press("Enter");
  await expect(page.getByText("La contraseña no es correcta.")).toBeVisible();
  await field.fill("clave ñ 1");
  await field.press("Enter");
  await expect(page.getByText("nóminas.xlsx: se abre sin contraseña; 1 hoja desprotegida.")).toBeVisible();
  const file = await downloadFrom(page, page.getByRole("link", { name: /^Descargar/ }));
  expect(file.suggestedFilename()).toBe("nóminas-desbloqueado.xlsx");
  const after = unzipSync(new Uint8Array(readFileSync(await file.path())));
  expect(strFromU8(after["xl/worksheets/sheet1.xml"])).toBe("<worksheet><sheetData/></worksheet>");
  expect(sent).toEqual([]);
});

test("poner contraseña: sin escribirla se pide, y el archivo solo se abre con ella; no se recuerda", async ({
  page,
}) => {
  const sent = watch(page);
  await page.goto("/es/proteger-office");
  await upload(page, "lista.xlsx", BOOK);
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("Escribe la contraseña que quieres ponerle.")).toBeVisible();
  const field = page.getByLabel("Contraseña para abrirlo", { exact: true });
  await expect(field).toHaveAttribute("type", "password");
  await field.fill("Muy secreta €");
  await page.getByRole("button", { name: "Mostrar contraseña" }).click();
  await expect(field).toHaveAttribute("type", "text");
  await page.getByRole("button", { name: "Ocultar contraseña" }).click();
  await expect(field).toHaveAttribute("type", "password");
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByText("Guarda bien la contraseña")).toBeVisible();
  const file = await downloadFrom(page, page.getByRole("link", { name: /^Descargar/ }));
  expect(file.suggestedFilename()).toBe("lista-protegido.xlsx");
  const locked = officeStreams(new Uint8Array(readFileSync(await file.path())))!;
  expect(decryptOffice(locked, "muy secreta €")).toBeNull();
  expect(decryptOffice(locked, "Muy secreta €")).toEqual(BOOK);
  expect(sent).toEqual([]);
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toContain("secreta");
  await page.reload();
  await expect(page.getByLabel("Contraseña para abrirlo", { exact: true })).toHaveValue("");
});

test("in English, an old .xls says what to do", async ({ page }) => {
  const old = Buffer.alloc(4096);
  old.set([0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1]);
  await page.goto("/en/unlock-office");
  await upload(page, "old.docx", old);
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page.locator("[data-tool-failure]")).toContainText("old.docx");
});
