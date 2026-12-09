import { describe, expect, it } from "vitest";

import { cloudConfig, fileSources } from "../src/lib/cloud-config";
import { buildCsp } from "../src/lib/csp";

describe("CSP por petición (12.4)", () => {
  it("lleva nonce, wasm y frame-ancestors, y Turnstile solo donde se sube algo", () => {
    process.env.PUBLIC_API_URL = "https://api.ejemplo.test";
    const tool = buildCsp("abc", "/es/comprimir-pdf");
    expect(tool).toContain("script-src 'self' 'nonce-abc' 'wasm-unsafe-eval' https://challenges.cloudflare.com");
    expect(tool).toContain("frame-ancestors 'none'");
    expect(tool).toContain("https://api.ejemplo.test");
    // Añadir un archivo desde un enlace pide sesión en la API también en las herramientas de navegador (D-298).
    const client = buildCsp("abc", "/es/unir-pdf");
    expect(client).toContain("challenges.cloudflare.com");
    process.env.IMPORT_URL_ENABLED = "false";
    expect(buildCsp("abc", "/es/unir-pdf")).not.toContain("challenges.cloudflare.com");
    expect(buildCsp("abc", "/es/comprimir-pdf")).toContain("challenges.cloudflare.com");
    delete process.env.IMPORT_URL_ENABLED;
    // Una página que no es de herramienta no lleva nada de terceros.
    expect(buildCsp("abc", "/es/precios")).not.toContain("challenges.cloudflare.com");
    // Los conversores pueden acabar en una herramienta de servidor.
    expect(buildCsp("abc", "/es/convertir-archivo")).toContain("challenges.cloudflare.com");
    expect(buildCsp("abc", "/en/file-converter")).toContain("challenges.cloudflare.com");
    // Página del firmante de solicitar-firmas: el código lleva Turnstile.
    expect(buildCsp("abc", "/es/firmar-documento")).toContain("challenges.cloudflare.com");
    expect(buildCsp("abc", "/en/sign-document")).toContain("challenges.cloudflare.com");
    expect(client).toContain("worker-src 'self' blob:");
  });
});

describe("Vista previa del resultado en la CSP (D-314)", () => {
  it("la imagen, el audio y el vídeo del servidor de descargas, solo en las páginas de herramientas", () => {
    process.env.PUBLIC_FILES_URL = "https://files.ejemplo.test";
    const tool = buildCsp("abc", "/es/quitar-fondo");
    expect(tool).toContain("img-src 'self' data: blob: https://files.ejemplo.test");
    expect(tool).toContain("media-src 'self' blob: https://files.ejemplo.test");
    expect(buildCsp("abc", "/en/file-converter")).toContain("media-src 'self' blob: https://files.ejemplo.test");
    // Fuera de las herramientas, nada del servidor de descargas para pintar; lo del navegador (blob:) sí.
    const other = buildCsp("abc", "/es/precios");
    expect(other).toContain("img-src 'self' data: blob:;");
    expect(other).toContain("media-src 'self' blob:;");
    delete process.env.PUBLIC_FILES_URL;
  });
});

describe("Google Drive, Dropbox y OneDrive en la CSP (8.2.4 y D-298)", () => {
  const keys = [
    "GDRIVE_ENABLED",
    "GOOGLE_PICKER_CLIENT_ID",
    "GOOGLE_PICKER_API_KEY",
    "DROPBOX_ENABLED",
    "DROPBOX_APP_KEY",
    "ONEDRIVE_ENABLED",
    "ONEDRIVE_CLIENT_ID",
    "IMPORT_URL_ENABLED",
  ];
  const reset = () => keys.forEach((k) => delete process.env[k]);

  it("sin flags no aparece ningún dominio de terceros", () => {
    reset();
    const csp = buildCsp("abc", "/es/unir-pdf");
    expect(csp).not.toMatch(/google|dropbox|live\.net|sharepoint/);
    // De serie solo hay enlace (y portapapeles, que no depende de nada).
    expect(fileSources()).toEqual({ gdrive: false, dropbox: false, onedrive: false, link: true });
  });

  it("con el flag y las claves se permiten solo en las páginas de herramientas", () => {
    reset();
    Object.assign(process.env, {
      GDRIVE_ENABLED: "true",
      GOOGLE_PICKER_CLIENT_ID: "id",
      GOOGLE_PICKER_API_KEY: "clave",
      DROPBOX_ENABLED: "true",
      DROPBOX_APP_KEY: "app",
    });
    const tool = buildCsp("abc", "/es/unir-pdf");
    expect(tool).toMatch(/script-src [^;]*https:\/\/apis\.google\.com[^;]*https:\/\/www\.dropbox\.com/);
    expect(tool).toMatch(/connect-src [^;]*https:\/\/www\.googleapis\.com/);
    expect(tool).toMatch(/frame-src [^;]*https:\/\/docs\.google\.com/);
    expect(buildCsp("abc", "/es/precios")).not.toMatch(/google|dropbox/);
    // Los conversores pintan la misma fila de orígenes.
    expect(buildCsp("abc", "/es/convertir-archivo")).toMatch(/script-src [^;]*https:\/\/www\.dropbox\.com/);
    reset();
  });

  it("OneDrive: su script y sus servidores de descarga, solo con el flag y el identificador", () => {
    reset();
    process.env.ONEDRIVE_ENABLED = "true";
    expect(buildCsp("abc", "/es/unir-pdf")).not.toContain("live.net");
    expect(cloudConfig().onedrive).toBeNull();
    process.env.ONEDRIVE_CLIENT_ID = "0000-id";
    const tool = buildCsp("abc", "/es/unir-pdf");
    expect(tool).toMatch(/script-src [^;]*https:\/\/js\.live\.net/);
    expect(tool).toMatch(/connect-src [^;]*https:\/\/\*\.1drv\.com[^;]*https:\/\/\*\.sharepoint\.com/);
    expect(cloudConfig().onedrive).toEqual({ clientId: "0000-id" });
    expect(fileSources().onedrive).toBe(true);
    process.env.IMPORT_URL_ENABLED = "false";
    expect(fileSources().link).toBe(false);
    reset();
  });

  it("el flag sin claves no activa nada", () => {
    reset();
    process.env.GDRIVE_ENABLED = "true";
    expect(buildCsp("abc", "/es/unir-pdf")).not.toContain("google");
    reset();
  });
});
