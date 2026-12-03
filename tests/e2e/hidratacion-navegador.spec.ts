import { expect, test, type Locator, type Page } from "@playwright/test";

import { waitHydrated } from "./hidratado";

// D-293: lo que se escribe, se elige o se marca antes de que React enganche la página (un móvil lento) no se pierde. El
// JavaScript de la página se retiene hasta haber tocado los campos: así la página está sin hidratar con seguridad, no según
// lo rápida que vaya la máquina.

async function openUnhydrated(page: Page, path: string): Promise<() => void> {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route(/\/_next\/static\/chunks\/.+\.js(\?.*)?$/, async (route) => {
    await gate;
    await route.continue();
  });
  // `load` espera a los scripts retenidos; el HTML del servidor ya está entero en DOMContentLoaded.
  await page.goto(path, { waitUntil: "domcontentloaded" });
  return release;
}

/** La prop que React tiene ahora para el campo, que es la de su estado. */
function reactProp(field: Locator, name: string): Promise<unknown> {
  return field.evaluate((el, prop) => {
    const key = Object.keys(el).find((k) => k.startsWith("__reactProps"));
    return key ? (el as unknown as Record<string, Record<string, unknown>>)[key][prop] : undefined;
  }, name);
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => console.error(`CSP ${e.violatedDirective} ${e.blockedURI}`));
  });
  page.on("console", (m) => {
    if (m.type() === "error" && m.text().startsWith("CSP")) throw new Error(m.text());
  });
});

test("opciones de una herramienta cambiadas antes de hidratar: texto, número, desplegable y casilla", async ({ page }) => {
  const release = await openUnhydrated(page, "/es/marca-de-agua-pdf");
  const text = page.getByLabel("Texto", { exact: true });
  const size = page.getByLabel("Tamaño (pt)");
  const position = page.getByLabel("Posición");
  const flatten = page.getByLabel("Aplanar las páginas para dificultar que se quite");
  await text.fill("BORRADOR");
  await size.fill("72");
  await position.selectOption("mosaico");
  await page.getByText("Opciones adicionales", { exact: true }).click();
  await flatten.check();
  expect(await reactProp(text, "value")).toBeUndefined(); // de verdad sin hidratar
  release();
  await waitHydrated(page, "input[type=checkbox]");
  await expect.poll(() => reactProp(text, "value")).toBe("BORRADOR");
  await expect.poll(async () => String(await reactProp(size, "value"))).toBe("72");
  await expect.poll(() => reactProp(position, "value")).toBe("mosaico");
  await expect.poll(() => reactProp(flatten, "checked")).toBe(true);
  await expect(text).toHaveValue("BORRADOR");
  await expect(flatten).toBeChecked();
});

test("mermaid-a-svg: el código pegado antes de hidratar se queda y se comprueba", async ({ page }) => {
  const release = await openUnhydrated(page, "/es/mermaid-a-svg");
  const editor = page.locator("[data-mermaid-code]");
  await editor.fill("flowchart LR\n  A[Año nuevo] --> ");
  release();
  // React 19 devuelve el textarea al ejemplo al hidratarlo; lo apuntado antes se repite encima.
  await expect(page.locator("[data-mermaid-problem]")).toBeVisible({ timeout: 30_000 });
  await expect(editor).toHaveValue("flowchart LR\n  A[Año nuevo] --> ");
});
