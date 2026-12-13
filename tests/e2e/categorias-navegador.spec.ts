import { expect, test } from "@playwright/test";

import { waitHydrated } from "./hidratado";

// D-271: cada categoría tiene su apartado en el menú y la portada ya no lista todas las herramientas.
test("el menú lleva a cada apartado y el apartado lista y filtra sus herramientas", async ({ page }) => {
  await page.goto("/es");
  const menu = page.getByRole("navigation", { name: "Categorías" });
  await expect(menu.getByRole("link")).toHaveCount(10);
  // La portada enseña las más usadas y las categorías con sus secciones (D-272), no las 300 herramientas.
  expect(await page.locator("main a[href^='/es/']").count()).toBeLessThan(100);

  await menu.getByRole("link", { name: "PDF", exact: true }).click();
  await expect(page).toHaveURL(/\/es\/herramientas-pdf$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Herramientas PDF");
  await expect(menu.getByRole("link", { name: "PDF", exact: true })).toHaveAttribute("aria-current", "page");
  const cards = page.locator("main li.tool-card");
  const total = await cards.count();
  expect(total).toBeGreaterThan(40);

  await page.getByRole("searchbox").fill("comprimir");
  await expect(cards.filter({ visible: true })).not.toHaveCount(total);
  await expect(page.getByRole("link", { name: /Comprimir PDF/ })).toBeVisible();
  await page.getByRole("searchbox").fill("zzzz-nada");
  // La región de estado está siempre en la página (vacía), para que el aviso se anuncie al aparecer.
  await expect(page.getByRole("status")).toHaveText(/^Ninguna herramienta de esta categoría coincide/);
  await expect(page.getByRole("status")).toBeVisible();
});

test("las migas de una herramienta llevan a su apartado, y el idioma al apartado equivalente", async ({ page }) => {
  await page.goto("/es/comprimir-pdf");
  await page.getByRole("navigation", { name: "Ruta de navegación" }).getByRole("link", { name: "PDF" }).click();
  await expect(page).toHaveURL(/\/es\/herramientas-pdf$/);
  await page.goto("/es/herramientas-3d");
  await page.getByRole("link", { name: "English" }).click();
  await expect(page).toHaveURL(/\/en\/3d-tools$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("3D tools");
});

test("en móvil la barra de categorías no saca la página por los lados", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 360, height: 780 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  await page.goto("/es/herramientas-datos");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  // El selector de idioma enseña «EN» y su nombre accesible empieza por ese texto (WCAG 2.5.3; axe lo marcaba).
  await expect(page.getByRole("link", { name: /^EN\b.*Cambiar a inglés/ })).toBeVisible();
  await ctx.close();
});

// D-272: cada categoría del menú tiene su submenú, por secciones.
test("en escritorio el submenú se abre al pasar el ratón y con el teclado", async ({ page }) => {
  await page.setViewportSize({ width: 1360, height: 900 });
  await page.goto("/es");
  const menu = page.getByRole("navigation", { name: "Categorías" });
  await expect(menu.getByRole("link", { name: "PDF a Word" })).toBeHidden();
  // Pasar el ratón antes de que React enganche la barra no abre nada (D-265).
  await waitHydrated(page, "[data-mm-caret]");
  await menu.getByRole("link", { name: "PDF", exact: true }).hover();
  await expect(menu.getByText("Convertir desde PDF")).toBeVisible();
  await expect(menu.getByRole("link", { name: "PDF a Word" })).toBeVisible();
  await menu.getByRole("link", { name: "PDF a Word" }).click();
  await expect(page).toHaveURL(/\/es\/pdf-a-word$/);
  await expect(menu.getByRole("link", { name: "PDF a Word" })).toBeHidden();

  const caret = menu.getByRole("button", { name: "Herramientas de: 3D" });
  await caret.focus();
  await page.keyboard.press("Enter");
  await expect(caret).toHaveAttribute("aria-expanded", "true");
  await expect(menu.getByText("Impresión 3D (G-code)")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(caret).toHaveAttribute("aria-expanded", "false");
  await expect(caret).toBeFocused();
  await expect(menu.getByText("Impresión 3D (G-code)")).toBeHidden();
});

// Sin la lista de los paneles (sin conexión, fallo del servidor) el panel se quedaba cargando para siempre.
// Sin service worker: en WebKit, page.route no ve las peticiones que pasan por él (sw.js reclama la página).
test.describe(() => {
  test.use({ serviceWorkers: "block" });
  test("si la lista del submenú no llega, lo dice y deja volver a intentarlo", async ({ page }) => {
    await page.setViewportSize({ width: 1360, height: 900 });
    await page.route("**/api/menu/**", (route) => route.fulfill({ status: 503, body: "" }));
    await page.goto("/es/ayuda");
    const menu = page.getByRole("navigation", { name: "Categorías" });
    await waitHydrated(page, "[data-mm-caret]");
    await menu.getByRole("button", { name: "Herramientas de: PDF" }).click();
    await expect(menu.getByRole("alert")).toContainText("No se ha podido cargar la lista de herramientas.");
    await expect(menu.getByRole("link", { name: "Ver todas" })).toHaveAttribute("href", "/es/herramientas-pdf");
    await page.unroute("**/api/menu/**");
    await menu.getByRole("button", { name: "Volver a intentar" }).click();
    await expect(menu.getByRole("link", { name: "PDF a Word" })).toBeVisible();
  });
});

test("en móvil el botón Menú abre una hoja con cada categoría como acordeón", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  await page.goto("/es/comprimir-pdf");
  const menu = page.getByRole("navigation", { name: "Categorías" });
  await expect(menu).toBeHidden();
  // Un toque antes de que React enganche «Menú» no hace nada (D-265): en WebKit, 1 de cada 3 rondas.
  await waitHydrated(page, "[data-mm-toggle]");
  await page.getByRole("button", { name: "Menú" }).tap();
  await expect(menu).toBeVisible();
  await menu.getByRole("button", { name: "Herramientas de: Datos" }).tap();
  await expect(menu.getByText("Mapas y GPS")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await menu.getByRole("link", { name: "GPX a KML" }).tap();
  await expect(page).toHaveURL(/\/es\/gpx-a-kml$/);
  await expect(menu).toBeHidden();
  await page.getByRole("button", { name: "Menú" }).tap();
  await expect(page.getByRole("button", { name: "Cerrar el menú" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  // El foco vuelve a «Menú» (se quedaba en el cuerpo: el botón aún estaba inerte al enfocarlo).
  await expect(page.getByRole("button", { name: "Menú" })).toBeFocused();
  await page.getByRole("button", { name: "Menú" }).tap();
  await page.getByRole("button", { name: "Cerrar el menú" }).tap();
  await expect(menu).toBeHidden();
  await expect(page.getByRole("button", { name: "Menú" })).toBeFocused();
  await ctx.close();
});

test("el apartado va por secciones, con un índice que lleva a cada una", async ({ page }) => {
  await page.goto("/es/herramientas-3d");
  const index = page.getByRole("navigation", { name: "Secciones de la categoría" });
  await expect(page.getByRole("heading", { level: 2, name: /CAD: STEP, IGES, DWG/ })).toBeVisible();
  await index.getByRole("link", { name: /Impresión 3D/ }).click();
  await expect(page).toHaveURL(/#gcode$/);
  await expect(page.getByRole("heading", { level: 2, name: /Impresión 3D/ })).toBeInViewport();
  // Al buscar, las secciones sin resultados desaparecen también del índice.
  await page.getByRole("searchbox").fill("gcode");
  await expect(page.getByRole("heading", { level: 2, name: /Convertir mallas/ })).toBeHidden();
  await expect(index.getByRole("link", { name: /Convertir mallas/ })).toBeHidden();
});

// D-301: la página de «no encontrada» propone las herramientas que se parecen a la dirección escrita, y una dirección del
// otro idioma lleva a la de este.
test("una dirección que no existe propone herramientas parecidas", async ({ page }) => {
  const response = await page.goto("/es/comprmir-pdf");
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Página no encontrada");
  // El título no cambia al de la portada al hidratar (la ruta da los mismos metadatos que not-found.tsx).
  await page.waitForLoadState("networkidle");
  await expect(page).toHaveTitle(/^Página no encontrada \|/);
  const similar = page.getByRole("region", { name: "¿Buscabas alguna de estas?" });
  await expect(similar.getByRole("link")).toHaveCount(1);
  await expect(similar.getByRole("link", { name: /Comprimir PDF/ })).toHaveAttribute("href", "/es/comprimir-pdf");

  // Varios tramos: la misma página, con su cabecera, en vez de la de fuera de /es y /en.
  expect((await page.goto("/es/pdf/a/excel"))?.status()).toBe(404);
  await expect(
    page.getByRole("region", { name: "¿Buscabas alguna de estas?" }).getByRole("link").first(),
  ).toHaveAttribute("href", "/es/pdf-a-excel");
  await expect(page.getByRole("navigation", { name: "Categorías" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(page).toHaveTitle(/^Página no encontrada \|/);

  // Nada parecido: las más usadas y los apartados.
  await page.goto("/en/zzzz");
  await expect(page.getByRole("region", { name: "Most used" }).getByRole("link")).toHaveCount(4);
  await expect(
    page.getByRole("navigation", { name: "Or start from a section" }).getByRole("link", { name: "PDF", exact: true }),
  ).toHaveAttribute("href", "/en/pdf-tools");

  await page.goto("/es/merge-pdf?origen=x");
  await expect(page).toHaveURL(/\/es\/unir-pdf\?origen=x$/);
});

// D-302: la ayuda va por temas, con los límites reales y un enlace a lo que resuelve cada duda; el contacto da el correo
// como enlace y qué incluir según el motivo.
test("la ayuda lleva a lo que resuelve cada duda y el contacto da el correo", async ({ page }) => {
  await page.goto("/es/ayuda");
  const topics = page.getByRole("navigation", { name: "Temas de la ayuda" });
  await expect(topics.getByRole("link")).toHaveCount(4);
  await topics.getByRole("link", { name: "Tu cuenta" }).click();
  await expect(page).toHaveURL(/\/es\/ayuda#cuenta$/);
  await expect(page.getByRole("heading", { level: 2, name: "Tu cuenta" })).toBeInViewport();
  const password = page.locator("#password");
  await expect(password.getByRole("heading", { level: 3 })).toHaveText("Mi PDF tiene contraseña");
  await expect(password.getByRole("link", { name: "Desbloquear PDF" })).toHaveAttribute("href", "/es/desbloquear-pdf");
  await expect(page.locator("#keep")).toContainText("Sin cuenta, 1 hora; con cuenta gratuita o con el pase, 24 horas.");
  await expect(page.locator("#delete").getByRole("link")).toHaveAttribute("href", "/es/cuenta#privacidad");
  await page.getByRole("link", { name: "Ir a Contacto" }).click();
  await expect(page).toHaveURL(/\/es\/contacto$/);
  await expect(page.getByRole("link", { name: /^Escribir a / })).toHaveAttribute("href", /^mailto:[^@]+@/);
  await expect(page.getByRole("link", { name: "Mi cuenta › Pase y compras" })).toHaveAttribute(
    "href",
    "/es/cuenta#compras",
  );

  await page.goto("/en/help#scanned");
  await expect(page.locator("#scanned").getByRole("link", { name: "OCR PDF" })).toHaveAttribute("href", "/en/ocr-pdf");
  await expect(page).toHaveTitle(/^Help \|/);
});

test("las páginas legales tienen índice, anclas y enlaces de verdad (D-304)", async ({ page }) => {
  await page.goto("/es/privacidad");
  const index = page.getByRole("navigation", { name: "En esta página" });
  await expect(index.getByRole("link")).toHaveCount(7);
  await index.getByRole("link", { name: "Tus derechos" }).click();
  await expect(page).toHaveURL(/\/es\/privacidad#derechos$/);
  await expect(page.getByRole("heading", { level: 2, name: "Tus derechos" })).toBeInViewport();
  const prose = page.locator(".legal-prose");
  await expect(prose.getByRole("link", { name: /@/ }).first()).toHaveAttribute("href", /^mailto:[^@]+@/);
  await expect(prose.getByRole("link", { name: "Mi cuenta" }).last()).toHaveAttribute("href", "/es/cuenta#privacidad");
  await expect(prose.getByRole("link", { name: "aepd.es" })).toHaveAttribute("href", "https://www.aepd.es");
  const more = page.getByRole("navigation", { name: "Ver también" });
  await expect(more.getByRole("link")).toHaveText(["Términos de uso", "Aviso legal", "Contacto"]);

  // La ayuda y el contacto llevan al apartado que toca.
  await page.goto("/es/contacto");
  await expect(page.getByRole("link", { name: "política de privacidad" })).toHaveAttribute(
    "href",
    "/es/privacidad#derechos",
  );

  await page.goto("/en/terms#pase");
  await expect(page.getByRole("heading", { level: 2, name: "24-hour pass" })).toBeInViewport();
  await expect(page.locator(".legal-prose").getByRole("link", { name: "Pricing" })).toHaveAttribute(
    "href",
    "/en/pricing#comparar",
  );

  // Sin apartados no hay índice.
  await page.goto("/es/aviso-legal");
  await expect(page.getByRole("navigation", { name: "En esta página" })).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "Ver también" }).getByRole("link")).toHaveText([
    "Política de privacidad",
    "Términos de uso",
    "Contacto",
  ]);
});
