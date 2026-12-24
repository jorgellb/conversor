import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { expect, test, type Page } from "@playwright/test";

// D-414: lo que web-a-pdf y captura-web hacen en una página antes de imprimirla o fotografiarla. El guion se lo pasa el
// servidor a Gotenberg, que lo evalúa en Chromium cada décima de segundo hasta que devuelve `true`; aquí se hace lo mismo.
const SCRIPT = readFileSync(resolve(__dirname, "../../packages/tools/tools/office/pagina.js"), "utf8");
const SITE = "https://pagina.example/";
const PIXEL = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
  "base64",
);
const LONG = Array.from(
  { length: 60 },
  (_, i) => `<p>Párrafo ${i} de la noticia, con texto de sobra para llenar un renglón.</p>`,
).join("");

const NONCE = "style-src 'nonce-propio'";

type Options = { limpiar?: boolean; recorrer?: boolean; hojas?: boolean };

/** Como Gotenberg: la misma expresión una y otra vez hasta que dice que ha acabado. */
async function prepare(page: Page, options: Options = {}) {
  const call = `(() => {\n${SCRIPT}\nreturn prepararPagina(${JSON.stringify({ limpiar: true, recorrer: true, hojas: true, ...options })});\n})()`;
  expect(await page.evaluate(call), "la primera vez solo empieza").toBe(false);
  await expect.poll(() => page.evaluate(call), { timeout: 30_000, intervals: [100] }).toBe(true);
}

async function prepared(page: Page, html: string, options: Options = {}) {
  await page.route(`${SITE}**`, (route) =>
    route.request().url() === SITE
      ? route.fulfill({
          contentType: "text/html; charset=utf-8",
          body: `<!doctype html><html><body>${html}</body></html>`,
        })
      : route.fulfill({ contentType: "image/png", body: PIXEL }),
  );
  await page.setViewportSize({ width: 780, height: 437 });
  await page.goto(SITE);
  await prepare(page, options);
}

/** Hojas del PDF que daría Chromium. */
async function sheets(page: Page): Promise<number> {
  const pdf = (await page.pdf({ format: "A4" })).toString("latin1");
  return (pdf.match(/\/Type\s*\/Page\b/g) ?? []).length;
}

const position = (page: Page, selector: string) =>
  page.locator(selector).evaluate((el) => getComputedStyle(el).position);

test("los avisos de cookies se van, floten o no, y no se acepta nada", async ({ page }) => {
  await prepared(
    page,
    `<div id="dentro"><h2>Información sobre cookies <button onclick="document.title='aceptado'">Aceptar cookies</button></h2>
       <div>Este sitio utiliza cookies propias y de terceros. Más información en nuestra política.</div></div>
     <h1>Noticia</h1>${LONG}
     <div id="onetrust-consent-sdk" style="position:fixed;inset:0;background:#0008">Valoramos su privacidad</div>
     <div id="propio" style="position:fixed;bottom:0;left:0;right:0">Usamos cookies para mejorar. <a href="#">Acepto</a></div>
     <footer><a href="/cookies">Política de cookies</a> <span id="pie">Aviso legal</span></footer>`,
  );
  for (const id of ["#dentro", "#onetrust-consent-sdk", "#propio"]) await expect(page.locator(id)).toBeHidden();
  for (const shown of ["h1", "#pie", "p >> nth=59"]) await expect(page.locator(shown)).toBeVisible();
  expect(await page.title()).toBe("");
});

test("la cabecera fija sale una vez, aunque la web la vuelva a fijar, y lo que flota no tapa el texto", async ({
  page,
}) => {
  await prepared(
    page,
    `<header id="cabecera" style="position:fixed;top:0;left:0;width:100%;height:50px"><div style="width:2000px">Diario</div></header>
     <nav id="secciones" style="position:sticky;top:50px">Secciones</nav>${LONG}
     <button id="chat" style="position:fixed;right:10px;bottom:10px">Chat</button>
     <script>addEventListener("scroll", () => { cabecera.setAttribute("style", "position:fixed;top:0;left:0;width:100%;height:50px") })</script>`,
  );
  await page.evaluate(() => scrollTo(0, 300));
  await page.waitForTimeout(100);
  expect(await position(page, "#cabecera")).toBe("absolute");
  expect(await position(page, "#secciones")).toBe("relative");
  await expect(page.locator("#chat")).toBeHidden();
  // Fija no ensanchaba la página; suelta, tampoco.
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(780);
});

test("un muro de registro se queda como está", async ({ page }) => {
  await prepared(
    page,
    `<h1>Noticia</h1>${LONG}<div id="muro" style="position:fixed;inset:0;background:#fff">Suscríbete para seguir leyendo</div>`,
  );
  await expect(page.locator("#muro")).toBeVisible();
  expect(await position(page, "#muro")).toBe("fixed");
});

test("un menú escondido con «Iniciar sesión» no pasa por muro: la página bloqueada por el aviso se imprime entera", async ({
  page,
}) => {
  await prepared(
    page,
    `<style>html{height:100%} body{position:fixed;overflow:hidden;height:100%;margin:0}</style>
     <div id="menu" style="position:fixed;top:0;left:-780px;width:780px;height:437px">Iniciar sesión</div>
     <div id="didomi-host" style="position:fixed;inset:0">Aviso</div><h1>Noticia</h1>${LONG}`,
  );
  expect(await position(page, "body")).toBe("static");
  expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeGreaterThan(1500);
});

test("las fotos que esperan a ser vistas se cargan", async ({ page }) => {
  await prepared(
    page,
    `${LONG}<img id="perezosa" loading="lazy" src="/a.png" width="300" height="200">${LONG}${LONG}
     <div id="aparece" style="height:50px"></div>
     <script>new IntersectionObserver((seen) => { if (seen[0].isIntersecting) aparece.innerHTML = '<img id="tardia" src="/b.png" width="300">' }).observe(aparece)</script>`,
  );
  for (const id of ["#perezosa", "#tardia"])
    expect(await page.locator(id).evaluate((img) => (img as HTMLImageElement).naturalWidth), id).toBe(1);
  expect(await page.evaluate(() => scrollY)).toBe(0);
});

test("una caja que Chrome no sabe partir no deja la primera hoja en blanco", async ({ page }) => {
  const blocks = Array.from({ length: 10 }, (_, i) => `<section style="height:230px">Bloque ${i}</section>`).join("");
  const html = `<header style="height:300px">Diario</header><main style="display:inline-block;width:100%">${blocks}</main>`;
  await prepared(page, html, { hojas: false });
  const before = await sheets(page);
  await page.unrouteAll();
  await prepared(page, html);
  expect([before, await sheets(page)]).toEqual([4, 3]);
});

test("una web que se mueve dentro de un recuadro se imprime entera", async ({ page }) => {
  await prepared(
    page,
    `<div style="height:100vh;overflow:hidden"><main style="height:100%;overflow-y:auto">${LONG}</main></div>`,
  );
  expect(await sheets(page)).toBeGreaterThan(1);
});

test("la política de seguridad de la web no impide prepararla", async ({ page }) => {
  await page.route(`${SITE}estricta`, (route) =>
    route.fulfill({
      contentType: "text/html; charset=utf-8",
      headers: { "content-security-policy": NONCE },
      body: `<!doctype html><style nonce="propio">#barra{position:sticky;top:0} #aviso{position:fixed;bottom:0}</style>
        <div id="barra">Diario</div>${LONG}<div id="aviso">Usamos cookies</div>`,
    }),
  );
  await page.goto(`${SITE}estricta`);
  await prepare(page);
  expect(await position(page, "#barra")).toBe("relative");
  await expect(page.locator("#aviso")).toBeHidden();
});

test("sin «limpiar» no se quita nada", async ({ page }) => {
  await prepared(page, `${LONG}<div id="onetrust-consent-sdk" style="position:fixed;bottom:0">Cookies</div>`, {
    limpiar: false,
  });
  await expect(page.locator("#onetrust-consent-sdk")).toBeVisible();
});
