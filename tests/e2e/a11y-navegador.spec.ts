// Accesibilidad automática (WCAG 2.2 AA con axe) en una muestra de páginas y de vistas en uso, y foco no tapado por las
// barras pegadas (WCAG 2.4.11). El barrido completo (las 666 páginas de herramienta, los apartados y las páginas fijas,
// es y en, escritorio y móvil) se hizo con el mismo axe; aquí queda una página de cada plantilla y los editores, que
// son los que tienen barras pegadas encima de lo que recibe el foco.
import { readFileSync } from "node:fs";

import { PDFDocument, StandardFonts } from "@cantoo/pdf-lib";
import { expect, test, type Page } from "@playwright/test";

import { waitHydrated } from "./hidratado";

// Por `evaluate`, que la CSP de la página (con nonce) no bloquea, a diferencia de un <script> añadido.
const AXE = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

type AxeResult = { violations: { id: string; nodes: { target: string[] }[] }[] };

/** Violaciones de axe en la página tal como está, como «regla: selectores» para que el fallo diga dónde. */
async function axeViolations(page: Page): Promise<string[]> {
  await page.evaluate(AXE);
  const violations = await page.evaluate(async (tags) => {
    const axe = (window as unknown as { axe: { run: (c: unknown, o: unknown) => Promise<AxeResult> } }).axe;
    const result = await axe.run(document, { runOnly: { type: "tag", values: tags }, resultTypes: ["violations"] });
    return result.violations;
  }, TAGS);
  return violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
}

async function pdfFile(pages = 3) {
  const doc = await PDFDocument.create();
  const font = await doc.embedFont(StandardFonts.Helvetica);
  for (let i = 0; i < pages; i++) {
    doc.addPage([595, 842]).drawText(`Página ${i + 1}`, { x: 60, y: 760, size: 24, font });
  }
  return { name: "doc.pdf", mimeType: "application/pdf", buffer: Buffer.from(await doc.save()) };
}

async function openEditor(page: Page, slug: string) {
  await page.goto(`/es/${slug}`);
  await waitHydrated(page, "main input[type=file]");
  await page
    .locator("main input[type=file]")
    .first()
    .setInputFiles(await pdfFile());
  await expect(page.locator("svg[data-lienzo]").first()).toBeVisible({ timeout: 30_000 });
}

/**
 * Arriba del todo: con la página desplazada, axe da por tapados (`target-size`) los botones que pasan en ese momento
 * por debajo de la barra pegada, que se ven al desplazar. Lo que se comprueba es la barra y lo que tapa de por sí.
 */
const toTop = (page: Page) => page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));

// Una página de cada plantilla: portada, apartado, herramienta (es y en), conversor, páginas fijas y la 404.
const SAMPLE = [
  "/es",
  "/en/pdf-tools",
  "/es/herramientas-imagen",
  "/es/unir-pdf",
  "/en/compress-image",
  "/es/convertir-archivo",
  "/es/precios",
  "/en/sign-in",
  "/es/ayuda",
  "/es/privacidad",
  "/es/no-existe-esta-pagina",
];

for (const [label, device] of [
  ["escritorio", { viewport: { width: 1280, height: 900 } }],
  ["móvil", { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }],
] as const) {
  test.describe(`axe en ${label}`, () => {
    test.use({ ...device, serviceWorkers: "block" });

    test("una página de cada plantilla, sin violaciones de WCAG 2.2 AA", async ({ page }) => {
      for (const path of SAMPLE) {
        await page.goto(path);
        await waitHydrated(page, "header button");
        expect(await axeViolations(page), path).toEqual([]);
      }
    });

    // En el móvil, el grupo del final de la barra (Deshacer, Borrar) iba pegado encima de la fila que se desliza y
    // dejaba los botones del borde con menos de 24 px a la vista (target-size, WCAG 2.5.8).
    test("editar-pdf con un objeto y firmar-pdf con el diálogo de firma abierto", async ({ page }) => {
      await openEditor(page, "editar-pdf");
      await page.getByRole("button", { name: "Rectángulo", exact: true }).press("Enter");
      await expect(page.getByRole("button", { name: "Rectángulo, página 1" })).toBeFocused();
      await toTop(page);
      expect(await axeViolations(page), "editar-pdf").toEqual([]);

      await openEditor(page, "firmar-pdf");
      await page.getByRole("button", { name: "Firma", exact: true }).click();
      await expect(page.locator("dialog[open]")).toBeVisible();
      expect(await axeViolations(page), "firmar-pdf con el diálogo").toEqual([]);
    });

    test("crear-formulario-pdf con un campo elegido y sus propiedades", async ({ page }) => {
      await page.goto("/es/crear-formulario-pdf");
      await waitHydrated(page, "main button");
      await page.getByRole("button", { name: "Empezar con una página en blanco" }).click();
      const sheet = page.getByLabel("Página 1");
      await expect(sheet).toBeVisible();
      await page.getByRole("button", { name: "Texto", exact: true }).click();
      const box = (await sheet.boundingBox())!;
      await sheet.click({ position: { x: box.width * 0.3, y: box.height * 0.3 } });
      await expect(page.getByRole("complementary", { name: "Propiedades del campo" })).toBeVisible();
      await toTop(page);
      expect(await axeViolations(page)).toEqual([]);
    });
  });
}

/** Lo que tiene el foco y la barra: «nombre (arriba–abajo)» si queda por encima del borde de abajo de la barra. */
async function focusUnderBar(page: Page, bar: string): Promise<string | null | undefined> {
  return page.evaluate((sel) => {
    const el = document.activeElement as HTMLElement | null;
    const toolbar = document.querySelector(sel);
    if (!el || el === document.body || !toolbar) return undefined;
    if (toolbar.contains(el)) return undefined;
    const r = el.getBoundingClientRect();
    const limit = toolbar.getBoundingClientRect().bottom;
    const name = el.getAttribute("aria-label") ?? el.textContent?.trim().slice(0, 40);
    return r.top < limit - 1
      ? `${name} (${Math.round(r.top)}–${Math.round(r.bottom)}, barra hasta ${Math.round(limit)})`
      : null;
  }, bar);
}

test.describe("foco no tapado (WCAG 2.4.11)", () => {
  test.use({ serviceWorkers: "block", reducedMotion: "reduce" });

  // Al subir con Mayús+Tab el navegador trae cada control justo al borde de arriba de la ventana, que es donde está la
  // barra pegada: los botones de cada página (Subir, Girar, Borrar…) quedaban detrás. El editor reserva el alto de la
  // barra en `scroll-padding` (useStickyScrollPadding, lib/sticky-bar.ts).
  test("editar-pdf: al subir con Mayús+Tab ningún control de las páginas queda detrás de la barra", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await openEditor(page, "editar-pdf");
    // Un objeto en la página 1 va en el orden del foco detrás de las páginas: de él, Mayús+Tab salta a los botones de
    // la página 3, que llegan por arriba, que es lo que tapaba la barra.
    await page.getByRole("button", { name: "Rectángulo", exact: true }).press("Enter");
    await page.getByRole("button", { name: "Guardar PDF" }).focus();
    const hidden: string[] = [];
    let steps = 0;
    for (; steps < 80; steps++) {
      await page.keyboard.press("Shift+Tab");
      const state = await focusUnderBar(page, "main [role=toolbar]");
      if (state === undefined) break;
      if (state) hidden.push(state);
    }
    expect(steps, "llega a la barra").toBeGreaterThan(10);
    expect(hidden).toEqual([]);
  });

  // En el móvil la barra es una fila que se desliza: el botón que recibe el foco se trae a la vista dentro de ella y
  // no queda debajo del grupo del final (Deshacer, Borrar), que antes iba pegado encima.
  test("editar-pdf en el móvil: con Tab por la barra, cada herramienta se ve entera", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await openEditor(page, "editar-pdf");
    const bar = page.getByRole("toolbar", { name: "Herramientas" });
    await bar.getByRole("button").first().focus();
    const covered: string[] = [];
    for (let i = 0; i < 30; i++) {
      const hit = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement;
        const r = el.getBoundingClientRect();
        const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return top && (el.contains(top) || top.contains(el)) ? null : (el.getAttribute("aria-label") ?? el.textContent);
      });
      if (hit) covered.push(hit);
      await page.keyboard.press("Tab");
      if (!(await bar.evaluate((b) => b.contains(document.activeElement)))) break;
    }
    expect(covered).toEqual([]);
  });
});
