import { expect, test, type Page, type Route } from "@playwright/test";

// IA (F3) con el servidor simulado: cuenta, aviso de 6.6 con casilla obligatoria, peticiones que quedan y «no disponible
// temporalmente». El trabajo real (proveedor falso, reservas y caché) lo prueba pytest (tests/test_ia.py).
const WEB = process.env.WEB_URL ?? "http://127.0.0.1:3100",
  API = "http://127.0.0.1:8100",
  UP = "http://127.0.0.1:8180",
  FILES = "http://127.0.0.1:8190";
const cors = {
  "Access-Control-Allow-Origin": WEB,
  "Access-Control-Allow-Methods": "GET, POST, PATCH, HEAD, OPTIONS",
  "Access-Control-Allow-Headers":
    "Authorization, Content-Type, Accept-Language, Tus-Resumable, Upload-Length, Upload-Offset, Upload-Metadata, Upload-Defer-Length, X-Requested-With",
  "Access-Control-Expose-Headers": "Location, Upload-Offset, Upload-Length, Tus-Resumable",
};
const PDF = Buffer.from(
  "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n",
);

function jwt(): string {
  const part = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${part({ alg: "EdDSA" })}.${part({ sub: "u-e2e", exp: Math.floor(Date.now() / 1000) + 900 })}.firma`;
}

async function signedIn(page: Page) {
  await page.route("**/api/auth/get-session**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        user: { id: "u-e2e", email: "ana@ejemplo.test", name: "Ana", emailVerified: true },
        session: { id: "s1", userId: "u-e2e", expiresAt: new Date(Date.now() + 86_400_000).toISOString() },
      }),
    }),
  );
  await page.route("**/api/auth/token**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ token: jwt() }) }),
  );
}

function budget(tools: Record<string, boolean>, remaining = 3) {
  return {
    user: { used: 3 - remaining, limit: 3, remaining },
    per_task: 5,
    pages_per_task: 30,
    available: true,
    pro_only: false,
    reset_at: "2026-11-06T00:00:00+00:00",
    reset_local: "01:00",
    consent_required: true,
    consent_version: "2026-11-05",
    tools,
  };
}

test("resumir-pdf: sin cuenta pide iniciar sesión; con cuenta, el aviso es obligatorio y viaja con el trabajo", async ({
  page,
}) => {
  await page.goto("/es/resumir-pdf");
  await expect(page.getByRole("heading", { name: "Resumir PDF" })).toBeVisible();
  const panel = page.locator("[data-ai-panel]");
  await expect(panel).toContainText("Herramienta de IA en pruebas, sujeta a disponibilidad diaria.");
  await expect(panel).toContainText("Las herramientas de IA necesitan una cuenta gratuita.");
  await expect(panel.getByRole("link", { name: "Iniciar sesión" })).toHaveAttribute("href", "/es/entrar");

  await signedIn(page);
  let created: Record<string, unknown> = {};
  let offset = 0;
  await page.route(`${UP}/**`, (route: Route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    if (req.method() === "POST")
      return route.fulfill({
        status: 201,
        headers: { ...cors, Location: `${UP}/files/subida1`, "Tus-Resumable": "1.0.0" },
      });
    if (req.method() === "PATCH") {
      offset += req.postDataBuffer()?.length ?? 0;
      return route.fulfill({
        status: 204,
        headers: { ...cors, "Upload-Offset": String(offset), "Tus-Resumable": "1.0.0" },
      });
    }
    return route.fulfill({
      status: 200,
      headers: { ...cors, "Upload-Offset": String(offset), "Upload-Length": String(offset), "Tus-Resumable": "1.0.0" },
    });
  });
  await page.route(`${API}/**`, (route: Route) => {
    const req = route.request();
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    if (req.url().endsWith("/v1/ai/budget")) {
      return route.fulfill({
        status: 200,
        headers: { ...cors, "Content-Type": "application/json" },
        body: JSON.stringify(budget({ "resumir-pdf": true })),
      });
    }
    if (req.method() === "POST" && req.url().endsWith("/v1/jobs")) {
      created = req.postDataJSON();
      return route.fulfill({
        status: 201,
        headers: { ...cors, "Content-Type": "application/json" },
        body: JSON.stringify({
          id: "j1",
          tool: "resumir-pdf",
          status: "succeeded",
          progress: 1,
          message: null,
          error: null,
          expires_at: null,
          inputs: [{ name: "acta.pdf", size: offset }],
          outputs: [
            {
              name: "acta-resumen.docx",
              size: 10,
              mime: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
              note: "Peticiones de IA usadas: 1.",
              url: `${FILES}/d/j1/acta-resumen.docx?t=x`,
              url_expires_in: 900,
            },
          ],
        }),
      });
    }
    return route.fulfill({ status: 404, headers: cors });
  });
  await page.reload();
  await expect(panel).toContainText("Te quedan 3 peticiones de IA hoy; se renuevan a las 01:00 (hora de Madrid).");
  await expect(panel).toContainText("Antes de usar la IA");
  await expect(panel).toContainText("puede estar fuera de la Unión Europea");
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "acta.pdf", mimeType: "application/pdf", buffer: PDF });
  const run = page.getByRole("button", { name: "Empezar", exact: true });
  await expect(run).toBeDisabled(); // sin la casilla no se puede empezar
  await panel.locator("[data-ai-consent]").check();
  await expect(run).toBeEnabled();
  await run.click();
  await expect(page.getByRole("link", { name: /acta-resumen\.docx/ }).first()).toBeVisible();
  expect(created).toMatchObject({ tool: "resumir-pdf", upload_ids: ["subida1"], ai_consent: true });
  // El consentimiento vale para el resto de la sesión.
  await page.reload();
  await expect(panel.locator("[data-ai-consent]")).toBeChecked();
});

test("resumir-pdf: sin modelo, «no disponible temporalmente»; sin peticiones, la hora de Madrid", async ({ page }) => {
  await signedIn(page);
  let tools = { "resumir-pdf": false };
  let remaining = 3;
  await page.route(`${API}/**`, (route: Route) => {
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    return route.fulfill({
      status: 200,
      headers: { ...cors, "Content-Type": "application/json" },
      body: JSON.stringify(budget(tools, remaining)),
    });
  });
  await page.goto("/en/summarize-pdf");
  const panel = page.locator("[data-ai-panel]");
  await expect(panel.locator("[data-ai-unavailable]")).toHaveText(/Temporarily unavailable/);
  await page
    .locator('input[type="file"]')
    .first()
    .setInputFiles({ name: "a.pdf", mimeType: "application/pdf", buffer: PDF });
  await panel.locator("[data-ai-consent]").check();
  await expect(page.getByRole("button", { name: "Start", exact: true })).toBeDisabled();
  tools = { "resumir-pdf": true };
  remaining = 0;
  await page.goto("/es/resumir-pdf");
  await expect(panel).toContainText(
    "Hoy ya no te quedan peticiones de IA. Vuelve a partir de las 01:00 (hora de Madrid).",
  );
});

test("lote B de F3: formularios de preguntas, fichas, presentación y traducción con sus opciones dependientes", async ({
  page,
}) => {
  await page.goto("/es/generador-de-preguntas");
  await expect(page.getByRole("heading", { name: "Generador de preguntas" })).toBeVisible();
  await expect(page.getByLabel("Número de preguntas")).toHaveValue("10");
  await expect(page.getByLabel("Opciones por pregunta")).toBeVisible();
  await page.getByLabel("Tipo de pregunta").selectOption("verdadero_falso");
  await expect(page.getByLabel("Opciones por pregunta")).toHaveCount(0); // solo con test o mezcla
  await expect(page.getByLabel("Soluciones")).toBeVisible();
  await page.getByLabel("Formato").selectOption("gift");
  await expect(page.getByLabel("Soluciones")).toHaveCount(0); // Moodle ya lleva las correctas
  await expect(page.locator("[data-ai-panel]")).toContainText("Las herramientas de IA necesitan una cuenta gratuita.");

  await page.goto("/es/pdf-a-fichas");
  await expect(
    page.getByLabel("Formato").locator("option", { hasText: "Anki o Quizlet (TXT con tabuladores)" }),
  ).toHaveCount(1);
  await page.goto("/es/pdf-a-presentacion");
  await expect(page.getByLabel("Notas del orador")).toBeChecked();
  await expect(page.getByLabel("Número de diapositivas (con la portada)")).toHaveValue("10");
  await page.goto("/en/translate-pdf");
  await expect(page.getByRole("heading", { name: "Translate PDF" })).toBeVisible();
  await expect(page.getByLabel("Translate into")).toHaveValue("en");
  await page.getByText("More options", { exact: true }).click();
  await expect(page.getByLabel("Terms not to translate (one per line)")).toBeVisible();
});

test("lote C de F3: imagen a texto sin IA, imagen a Excel con la IA opcional y ticket a Excel", async ({ page }) => {
  // imagen-a-texto: OCR local (6.3: 0 peticiones), sin panel de IA ni consentimiento.
  await page.goto("/es/imagen-a-texto");
  await expect(page.getByRole("heading", { name: "Imagen a texto" })).toBeVisible();
  await expect(page.locator("[data-ai-panel]")).toHaveCount(0);
  await expect(page.locator('input[type="file"]').first()).toHaveAttribute(
    "accept",
    // Con los alias que el servidor ya entendía (D-332).
    ".jpg,.png,.webp,.tiff,.bmp,.gif,.jpeg,.tif",
  );
  await expect(page.getByLabel("Idiomas del texto")).toHaveValue("spa, eng");
  await expect(page.getByLabel("Salida")).toHaveValue("txt");
  await expect(
    page.getByLabel("Salida").locator("option", { hasText: "PDF con capa de texto (buscable)" }),
  ).toHaveCount(1);
  await expect(page.getByLabel("Enderezar")).toBeChecked();
  await page.getByText("Opciones adicionales", { exact: true }).click();
  await expect(page.getByLabel("Girar las imágenes que estén de lado o del revés")).not.toBeChecked();
  await expect(page.getByLabel("Un solo archivo con todas las imágenes")).not.toBeChecked();
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/); // contenido sin revisar (D-15)

  // imagen-a-excel: con «usar IA» (por defecto) pide cuenta; apagada, el panel de IA desaparece.
  await page.goto("/es/imagen-a-excel");
  await expect(page.getByRole("heading", { name: "Imagen a Excel" })).toBeVisible();
  const ia = page.getByLabel("Si no se reconoce la tabla, reconstruirla con IA (1 petición)");
  await expect(ia).toBeChecked();
  await expect(page.locator("[data-ai-panel]")).toContainText("Las herramientas de IA necesitan una cuenta gratuita.");
  await ia.uncheck();
  await expect(page.locator("[data-ai-panel]")).toHaveCount(0);
  await expect(page.locator('input[type="file"]').first()).toHaveAttribute(
    "accept",
    // Con los alias que el servidor ya entendía (D-332).
    ".jpg,.png,.webp,.tiff,.bmp,.gif,.jpeg,.tif",
  );
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  await expect(page.getByLabel("Formato")).toHaveValue("xlsx");
  await expect(page.getByLabel("Hojas")).toHaveValue("una_por_tabla");
  await expect(page.getByLabel("Separador")).toHaveCount(0); // solo en CSV
  await page.getByText("Opciones adicionales", { exact: true }).click();
  await expect(page.getByLabel("Convertir los números (1.234,56) en números de verdad")).toBeChecked();
  await expect(page.getByLabel("Idiomas del OCR")).toHaveValue("spa, eng");
  await page.getByLabel("Formato").selectOption("csv");
  await expect(page.getByLabel("Separador")).toHaveValue("coma");
  await expect(page.getByLabel("Hojas")).toHaveCount(0);
  await expect(page.getByLabel("Convertir los números (1.234,56) en números de verdad")).toHaveCount(0); // solo en XLSX

  // ticket-a-excel: hasta 20 tickets; las filas y el separador solo para CSV.
  await page.goto("/en/receipt-to-excel");
  await expect(page.getByRole("heading", { name: "Receipt to Excel" })).toBeVisible();
  await expect(page.locator("[data-ai-panel]")).toContainText("AI tools need a free account.");
  await expect(page.locator('input[type="file"]').first()).toHaveAttribute(
    "accept",
    // Con los alias que el servidor ya entendía (D-332).
    ".jpg,.png,.webp,.tiff,.bmp,.gif,.jpeg,.tif",
  );
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  await expect(page.getByLabel("Format")).toHaveValue("xlsx");
  await expect(page.getByLabel("CSV rows")).toHaveCount(0);
  await page.getByLabel("Format").selectOption("csv");
  await expect(page.getByLabel("CSV rows")).toHaveValue("ticket");
  await expect(page.getByLabel("Delimiter")).toHaveValue("punto_y_coma");
  await page.getByText("More options", { exact: true }).click();
  await expect(page.getByLabel("Receipt language (for OCR)")).toHaveValue("auto");

  // Las mismas opciones en español.
  await page.goto("/es/ticket-a-excel");
  await expect(page.getByRole("heading", { name: "Ticket a Excel" })).toBeVisible();
  await expect(page.getByLabel("Formato")).toHaveValue("xlsx");
  await expect(page.getByLabel("Filas del CSV")).toHaveCount(0);
  await page.getByLabel("Formato").selectOption("csv");
  await expect(page.getByLabel("Filas del CSV")).toHaveValue("ticket");
  await expect(page.getByLabel("Separador")).toHaveValue("punto_y_coma");
  await page.getByText("Opciones adicionales", { exact: true }).click();
  await expect(page.getByLabel("Idioma de los tickets (para el OCR)")).toHaveValue("auto");
});

test("lote E de F3: traducir subtítulos y resumir reunión, con sus opciones y los formatos de audio y vídeo", async ({
  page,
}) => {
  // traducir-subtitulos: subtítulos o, si no los hay, audio o vídeo (se transcriben antes en av.heavy).
  await page.goto("/es/traducir-subtitulos");
  await expect(page.getByRole("heading", { name: "Traducir subtítulos" })).toBeVisible();
  await expect(page.locator("[data-ai-panel]")).toContainText("Las herramientas de IA necesitan una cuenta gratuita.");
  await expect(page.locator('input[type="file"]').first()).toHaveAttribute(
    "accept",
    ".srt,.vtt,.ass,.mp3,.wav,.ogg,.opus,.m4a,.aac,.flac,.aiff,.wma,.amr,.mp4,.mov,.mkv,.webm,.avi,.oga,.aif,.ssa",
  );
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/); // contenido sin revisar (D-15)
  await expect(page.getByLabel("Traducir al")).toHaveValue("es");
  await expect(page.getByLabel("Traducir al").locator("option")).toHaveCount(12);
  await expect(page.getByLabel("Formato")).toHaveValue("mismo");
  await expect(page.getByLabel("Bilingüe: el original y debajo la traducción")).not.toBeChecked();
  await page.getByText("Opciones adicionales", { exact: true }).click();
  await expect(page.getByLabel("Idioma del original")).toHaveValue("auto");
  await expect(page.getByLabel("Caracteres por línea")).toHaveValue("42");
  await expect(page.getByLabel("Términos que no se traducen (uno por línea)")).toHaveValue("");
  await expect(page.getByLabel("Desde (h:mm:ss)")).toHaveValue("0:00");
  await expect(page.getByLabel("Hasta (vacío: hasta el final)")).toHaveValue("");
  await expect(page.getByLabel("Precisión de la transcripción (audio o vídeo)")).toHaveValue("normal");

  // resumir-reunion: grabaciones de audio o vídeo (sin subtítulos), acta en Word por defecto.
  await page.goto("/es/resumir-reunion");
  await expect(page.getByRole("heading", { name: "Resumir reunión" })).toBeVisible();
  await expect(page.locator("[data-ai-panel]")).toContainText("Las herramientas de IA necesitan una cuenta gratuita.");
  await expect(page.locator('input[type="file"]').first()).toHaveAttribute(
    "accept",
    ".mp3,.wav,.ogg,.opus,.m4a,.aac,.flac,.aiff,.wma,.amr,.mp4,.mov,.mkv,.webm,.avi,.oga,.aif",
  );
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  await expect(page.getByLabel("Idioma de la reunión")).toHaveValue("auto");
  await expect(page.getByLabel("Extensión del resumen")).toHaveValue("media");
  await expect(page.getByLabel("Idioma del resumen")).toHaveValue("reunion");
  for (const label of [
    "Temas tratados",
    "Decisiones",
    "Tareas, con responsable y fecha si se dicen",
    "Preguntas abiertas",
  ]) {
    await expect(page.getByLabel(label, { exact: true })).toBeChecked();
  }
  await expect(page.getByLabel("Añadir la transcripción completa al final")).not.toBeChecked();
  await expect(page.getByLabel("Formato")).toHaveValue("docx");

  // En inglés, con sus slugs.
  await page.goto("/en/summarize-meeting");
  await expect(page.getByRole("heading", { name: "Summarize meeting" })).toBeVisible();
  await expect(page.getByLabel("Summary language")).toHaveValue("reunion");
  await page.goto("/en/translate-subtitles");
  await expect(page.getByRole("heading", { name: "Translate subtitles" })).toBeVisible();
  await page.getByText("More options", { exact: true }).click();
  await expect(page.getByLabel("Characters per line")).toHaveValue("42");
  await expect(page.getByLabel("From (h:mm:ss)")).toHaveValue("0:00");
});
