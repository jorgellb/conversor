import { defineConfig } from "@playwright/test";

/**
 * Proyectos (16.1):
 * - navegador: herramientas de navegador contra `next start`; comprueba que el archivo no sale a la red.
 * - firefox y webkit (D-285): una parte de las de navegador en los otros dos motores.
 * - servidor: sistema completo con `docker compose up` (tus, API, workers, descargas y pago falso).
 * Regresión visual (16.1, D-144): referencias en __capturas__/<archivo>/ sin el sufijo del sistema (local y CI son Linux),
 * con una tolerancia pequeña para el suavizado de texto de cada versión de Chromium.
 */
const OTHER_BROWSERS =
  /\/(navegador|buscador-navegador|pestana-navegador|vista-previa-navegador|descargar-quieto-navegador|compartir-copiar-navegador|lista-archivos-navegador|vista-previa-opciones-navegador|vista-previa-imagen-navegador|recortar-imagen-navegador|censurar-imagen-navegador|girar-imagen-navegador|dividir-imagen-navegador|comprimir-office-navegador|claves-office-navegador|crear-zip-navegador|crear-gif-navegador|unir-office-navegador|marca-imagen-navegador|ajustar-imagen-navegador|leer-codigo-navegador|hidratacion-navegador|soltar-navegador|origenes-navegador|carga-lenta-navegador|categorias-navegador|editor|conversor-f5|imagenes-f5|letras-f5|tarjeta-f6|mermaid-f6|firmar-navegador-f4|formularios-f4)\.spec\.ts$/;

export default defineConfig({
  testDir: ".",
  timeout: 120_000,
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"]],
  snapshotPathTemplate: "{testDir}/__capturas__/{testFilePath}/{arg}{ext}",
  expect: {
    toHaveScreenshot: { maxDiffPixelRatio: 0.005, threshold: 0.2, animations: "disabled", caret: "hide", scale: "css" },
  },
  use: {
    trace: "retain-on-failure",
    acceptDownloads: true,
    // Navegador ya instalado en el sistema (opcional); en la CI se usa el de `npx playwright install`.
    launchOptions: process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {},
  },
  projects: [
    {
      name: "navegador",
      testMatch: /(navegador|editor|f1|f2|f3|f4|f5|f6|f7)\.spec\.ts/,
      use: { baseURL: process.env.WEB_URL ?? "http://127.0.0.1:3100" },
    },
    // Otros motores (D-285): las pruebas que no dependen de capturas de Chromium ni de sus permisos.
    // Firefox 159 (Playwright 1.65) abre en una pestaña lo que descarga si es WebP o AVIF, y Playwright no da la descarga;
    // sin esos tipos «visibles por dentro» la da como antes (D-291).
    ...(["firefox", "webkit"] as const).map((browserName) => ({
      name: browserName,
      testMatch: OTHER_BROWSERS,
      use: {
        browserName,
        baseURL: process.env.WEB_URL ?? "http://127.0.0.1:3100",
        launchOptions:
          browserName === "firefox"
            ? { firefoxUserPrefs: { "browser.download.viewableInternally.enabledTypes": "" } }
            : {},
      },
    })),
    {
      name: "servidor",
      testMatch: /servidor\.spec\.ts/,
      use: { baseURL: process.env.WEB_URL ?? "http://localhost:3000" },
    },
  ],
});
