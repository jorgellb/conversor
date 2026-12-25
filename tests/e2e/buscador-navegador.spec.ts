// Buscador de la cabecera (D-312): en todas las páginas, con «/» o Ctrl/⌘+K, erratas corregidas y teclado.
import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

// Por `evaluate`, que la CSP de la página (con nonce) no bloquea, a diferencia de un <script> añadido.
const AXE = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");

/** El atajo funciona cuando la página ha hidratado: se repite hasta que el diálogo se abre. */
async function shortcut(page: Page, keys: string) {
  const dialog = page.getByRole("dialog");
  await expect(async () => {
    await page.keyboard.press(keys);
    await expect(dialog).toBeVisible({ timeout: 500 });
  }).toPass({ timeout: 15_000 });
  return dialog;
}

test("desde una herramienta, «/» lo abre con las más usadas, corrige la errata y con las flechas y Enter lleva a la elegida", async ({
  page,
}) => {
  await page.goto("/es/comprimir-pdf");
  const dialog = await shortcut(page, "/");
  const input = dialog.getByRole("combobox", { name: "Buscar una herramienta" });
  await expect(input).toBeFocused();
  await expect(dialog.getByText("Las más usadas")).toBeVisible();
  const options = dialog.getByRole("option");
  await expect(options).toHaveCount(8);
  await expect(options.first()).toContainText("Comprimir PDF");

  await input.fill("pdf a wrod");
  await expect(dialog.getByText("Resultados para «pdf a word»")).toBeVisible();
  await expect(options.first()).toContainText("PDF a Word");
  await expect(options.first()).toHaveAttribute("aria-selected", "true");
  await input.press("ArrowDown");
  await expect(options.nth(1)).toHaveAttribute("aria-selected", "true");
  await expect(input).toHaveAttribute("aria-activedescendant", (await options.nth(1).getAttribute("id"))!);
  await input.press("ArrowUp");
  await expect(options.first()).toHaveAttribute("aria-selected", "true");
  await input.press("Enter");
  await expect(page).toHaveURL(/\/es\/pdf-a-word$/);
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("PDF a Word");
});

test.describe("con la conexión lenta", () => {
  test.use({ serviceWorkers: "block" }); // si la petición sale del service worker, WebKit no deja retrasarla

  test("Intro antes de que llegue la lista abre lo buscado en cuanto llega", async ({ page }) => {
    let release = () => {};
    const ready = new Promise<void>((resolve) => (release = resolve));
    await page.route("**/api/search/es", async (route) => {
      await ready;
      await route.continue();
    });
    await page.goto("/es/comprimir-pdf");
    const dialog = await shortcut(page, "/");
    const input = dialog.getByRole("combobox", { name: "Buscar una herramienta" });
    await input.fill("unir");
    await input.press("Enter");
    // Se sigue escribiendo: vale lo último que se busca, no la primera pulsación.
    await input.fill("pdf a word");
    await input.press("Enter");
    await expect(dialog.getByText("Cargando")).toBeVisible();
    release();
    await expect(page).toHaveURL(/\/es\/pdf-a-word$/);
    await expect(dialog).toBeHidden();
  });
});

test("en inglés con Ctrl+K; Esc lo cierra y el foco vuelve al botón; lo que no existe se dice", async ({ page }) => {
  await page.goto("/en/merge-pdf");
  const dialog = await shortcut(page, "Control+k");
  const input = dialog.getByRole("combobox", { name: "Search for a tool" });
  await input.fill("zapatos");
  await expect(dialog.getByText("No tool matches that name.")).toBeVisible();
  await input.fill("comprss pdf");
  await expect(dialog.getByText("Showing results for “compress pdf”")).toBeVisible();
  await expect(dialog.getByRole("option").first()).toHaveAttribute("data-href", "/en/compress-pdf");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  const button = page.getByRole("button", { name: "Search tools" });
  await button.click();
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(button).toBeFocused();
});

test("propone las usadas hace poco, el clic lleva a la herramienta y no salta al escribir en un campo", async ({
  page,
}) => {
  await page.addInitScript(() =>
    localStorage.setItem("conversor:recientes", JSON.stringify(["pdf-a-jpg", "girar-pdf"])),
  );
  await page.goto("/es");
  // En el buscador de la portada «/» es un carácter más.
  const home = page.locator("#buscar");
  await home.click();
  await home.pressSequentially("pdf/");
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(home).toHaveValue("pdf/");
  // La portada corrige también las erratas.
  await home.fill("comprmir");
  await expect(page.getByText("Resultados para «comprimir»")).toBeVisible();

  await page.getByRole("button", { name: "Buscar herramientas" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Usadas hace poco")).toBeVisible();
  await expect(dialog.getByRole("option")).toHaveText([/^PDF a JPG/, /^Girar PDF/]);
  await dialog.getByRole("option").nth(1).click();
  await expect(page).toHaveURL(/\/es\/girar-pdf$/);
});

test("en el móvil es una lupa con nombre, el diálogo ocupa el ancho y no hay fallos de accesibilidad", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/es/pdf-a-word");
  const button = page.getByRole("button", { name: "Buscar herramientas" });
  await expect(button).toBeVisible();
  await expect(button.locator(".site-search-text")).toBeHidden();
  await button.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("option").first()).toBeVisible();
  const box = (await dialog.boundingBox())!;
  expect(box.x).toBe(0);
  expect(box.width).toBe(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.evaluate(AXE);
  const violations = await page.evaluate(async () => {
    const axe = (
      window as unknown as {
        axe: { run: (c: unknown, o: unknown) => Promise<{ violations: { id: string; nodes: unknown[] }[] }> };
      }
    ).axe;
    const result = await axe.run(document.querySelector("dialog"), { runOnly: ["wcag2a", "wcag2aa", "wcag21aa"] });
    return result.violations.map((v) => `${v.id} (${v.nodes.length})`);
  });
  expect(violations).toEqual([]);
});

test("entiende cómo se piden las cosas, en la cabecera, en la portada y en el apartado (D-446)", async ({ page }) => {
  await page.goto("/es");
  const dialog = await shortcut(page, "/");
  await dialog.getByRole("combobox", { name: "Buscar una herramienta" }).fill("poner contraseña");
  await expect(dialog.getByRole("option").first()).toContainText("Proteger PDF");
  await page.keyboard.press("Escape");

  await page.locator("#buscar").fill("sacar audio de video");
  await expect(page.getByRole("link", { name: /MP4 a MP3/ }).first()).toBeVisible();

  await page.goto("/es/herramientas-imagen");
  await page.getByRole("searchbox").first().fill("foto carnet");
  await expect(page.getByRole("link", { name: /Recortar imagen/ }).first()).toBeVisible();
});
