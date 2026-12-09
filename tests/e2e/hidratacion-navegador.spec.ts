import { expect, test, type Locator, type Page } from "@playwright/test";

import { waitHydrated } from "./hidratado";

// D-293 y D-295: lo que se escribe, se elige o se marca antes de que React enganche la página (un móvil lento) no se pierde,
// y entregárselo a React no pisa lo que se siga escribiendo ni deja que lo recordado de otra visita mande sobre lo hecho a
// mano. El JavaScript de la página se retiene hasta haber tocado los campos: así la página está sin hidratar con seguridad,
// no según lo rápida que vaya la máquina.

// Las peticiones que atiende el service worker no pasan por `page.route`: en la segunda página de una misma prueba ya
// controla él la carga y el JavaScript llegaría sin retener.
test.use({ serviceWorkers: "block" });

async function openUnhydrated(page: Page, path: string): Promise<() => void> {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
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
    document.addEventListener("securitypolicyviolation", (e) =>
      console.error(`CSP ${e.violatedDirective} ${e.blockedURI}`),
    );
  });
  page.on("console", (m) => {
    if (m.type() === "error" && m.text().startsWith("CSP")) throw new Error(m.text());
  });
});

test("opciones de una herramienta cambiadas antes de hidratar: texto, número, desplegable y casilla", async ({
  page,
}) => {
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

test("lo que se sigue escribiendo justo al hidratar no vuelve a lo de antes", async ({ page }) => {
  const release = await openUnhydrated(page, "/es/marca-de-agua-pdf");
  const text = page.getByLabel("Texto", { exact: true });
  await text.fill("BORR");
  // Las teclas que estaban en cola llegan en cuanto React marca el campo como suyo (antes incluso del commit).
  await text.evaluate((el: HTMLInputElement) => {
    const channel = new MessageChannel();
    channel.port1.onmessage = () => {
      if (!Object.keys(el).some((k) => k.startsWith("__reactProps"))) return channel.port2.postMessage(0);
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(el, "BORRADOR");
      el.dispatchEvent(new InputEvent("input", { bubbles: true, data: "ADOR", inputType: "insertText" }));
    };
    channel.port2.postMessage(0);
  });
  release();
  await waitHydrated(page, "input[type=checkbox]");
  await expect.poll(() => reactProp(text, "value")).toBe("BORRADOR");
  // D-293 repetía lo apuntado («BORR») 50 ms después de hidratar.
  await page.waitForTimeout(300);
  expect(await reactProp(text, "value")).toBe("BORRADOR");
  await expect(text).toHaveValue("BORRADOR");
});

test("lo hecho a mano manda sobre lo recordado, y lo recordado sigue valiendo para lo demás", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem(
      "conversor:opciones:marca-de-agua-pdf",
      JSON.stringify({ texto: "RECORDADO", tamano: 64, posicion: "mosaico" }),
    );
    window.localStorage.setItem("mermaid-borrador", "flowchart LR\n  Borrador --> Viejo");
  });
  let release = await openUnhydrated(page, "/es/marca-de-agua-pdf");
  const text = page.getByLabel("Texto", { exact: true });
  await text.fill("BORRADOR");
  release();
  await waitHydrated(page, "input[type=checkbox]");
  await expect.poll(() => reactProp(text, "value")).toBe("BORRADOR");
  await expect.poll(async () => String(await reactProp(page.getByLabel("Tamaño (pt)"), "value"))).toBe("64");
  await expect.poll(() => reactProp(page.getByLabel("Posición"), "value")).toBe("mosaico");
  await expect(text).toHaveValue("BORRADOR");

  await page.unrouteAll({ behavior: "wait" });
  release = await openUnhydrated(page, "/es/mermaid-a-svg");
  const editor = page.locator("[data-mermaid-code]");
  await editor.fill("flowchart LR\n  Nuevo --> Ahora");
  release();
  await waitHydrated(page, "[data-mermaid-code]");
  await expect.poll(() => reactProp(editor, "value")).toBe("flowchart LR\n  Nuevo --> Ahora");
  await expect(editor).toHaveValue("flowchart LR\n  Nuevo --> Ahora");
});

test("sin tocar nada, al hidratar no se avisa a React de ningún cambio", async ({ page }) => {
  await page.addInitScript(() => {
    const seen: string[] = [];
    (window as unknown as { synthetic: string[] }).synthetic = seen;
    for (const type of ["input", "change", "click"]) {
      document.addEventListener(
        type,
        (e) => {
          if (!e.isTrusted) seen.push(`${type} ${(e.target as HTMLInputElement).type}`);
        },
        true,
      );
    }
  });
  // El color de serie va en mayúsculas y el navegador lo da en minúsculas: no es un cambio.
  await page.goto("/es/marca-de-agua-pdf");
  await waitHydrated(page, "input[type=color]");
  await expect.poll(() => reactProp(page.locator("input[type=color]"), "value")).toBe("#E67610");
  await page.waitForTimeout(200);
  expect(await page.evaluate(() => (window as unknown as { synthetic: string[] }).synthetic)).toEqual([]);
});
