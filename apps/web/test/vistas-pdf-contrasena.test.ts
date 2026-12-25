// Vistas propias de PDF (D-349): montar-pdf, copiar-de-pdf y marcadores-pdf piden la contraseña como la plantilla
// común, sin guardarla ni subirla.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { NextIntlClientProvider } from "next-intl";
import { createElement, type ComponentProps, type ComponentType, type PropsWithChildren } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import en from "../messages/en.json";
import es from "../messages/es.json";
import { lockedPdf, PdfPasswordForm } from "../src/components/PdfPasswordForm";

const Provider = NextIntlClientProvider as ComponentType<
  PropsWithChildren<Omit<ComponentProps<typeof NextIntlClientProvider>, "children">>
>;
const render = (locale: "es" | "en", child: ReturnType<typeof createElement>) =>
  renderToStaticMarkup(createElement(Provider, { locale, messages: locale === "es" ? es : en }, child));
const SRC = resolve(import.meta.dirname, "../src/components");

describe("contraseña de un PDF en las vistas propias", () => {
  it("el error del worker dice qué archivo pide contraseña y si la escrita no valía", () => {
    expect(lockedPdf({ code: "PASSWORD_REQUIRED", detail: "acta.pdf" })).toEqual({ name: "acta.pdf", wrong: false });
    expect(lockedPdf({ code: "WRONG_PASSWORD", detail: "acta.pdf" })).toEqual({ name: "acta.pdf", wrong: true });
    expect(lockedPdf({ code: "PASSWORD_REQUIRED" })).toBeNull();
    expect(lockedPdf({ code: "CORRUPT_FILE", detail: "pdf_damaged:acta.pdf" })).toBeNull();
    expect(lockedPdf(null)).toBeNull();
  });

  const form = (props: Partial<Parameters<typeof PdfPasswordForm>[0]> = {}) =>
    createElement(PdfPasswordForm, {
      name: "acta.pdf",
      wrong: false,
      submitLabel: "Abrir",
      onSubmit: () => undefined,
      ...props,
    });

  it("la etiqueta nombra el archivo, el cuadro es de contraseña y no se autocompleta", () => {
    const html = render("es", form());
    expect(html).toContain("Contraseña de acta.pdf");
    expect(html).toContain("El archivo está protegido con contraseña.");
    const input = html.match(/<input[^>]*>/)![0];
    expect(input).toContain('type="password"');
    expect(input).toContain('autoComplete="off"');
    expect(input).not.toContain("aria-invalid");
    expect(html).toContain(">Abrir</button>");
    expect(render("en", form({ submitLabel: "Open" }))).toContain("Password for acta.pdf");
  });

  it("con una contraseña mala lo dice y marca el cuadro; «No añadirlo» solo si la vista lo ofrece", () => {
    const html = render("es", form({ wrong: true }));
    expect(html).toContain("La contraseña no es correcta.");
    expect(html.match(/<input[^>]*>/)![0]).toContain('aria-invalid="true"');
    expect(html).not.toContain("No añadirlo");
    expect(render("es", form({ cancelLabel: "No añadirlo", onCancel: () => undefined }))).toContain("No añadirlo");
  });

  it("montar, copiar y marcadores la piden en lugar de mandar a «Desbloquear PDF»", () => {
    for (const file of ["f2/BoardEditor.tsx", "f2/CopyView.tsx", "f2/BookmarksEditor.tsx"]) {
      const text = readFileSync(resolve(SRC, file), "utf8");
      expect(text, file).toContain("<PdfPasswordForm");
      expect(text, file).not.toContain('t("locked"');
    }
    for (const messages of [es, en])
      for (const ns of ["board", "copy", "bookmarks"] as const) {
        expect(messages[ns], ns).not.toHaveProperty("locked");
        expect(messages[ns], ns).toHaveProperty("openLocked");
      }
  });

  it("la contraseña llega al worker al abrir y al guardar, y no se guarda en ningún sitio", () => {
    const board = readFileSync(resolve(SRC, "f2/BoardEditor.tsx"), "utf8");
    expect(board).toMatch(/askWorker<Opened>\("__open", file, \{\}, passwords\)/);
    expect(board).toMatch(/\{ docs \},\s*\(\) => undefined,\s*passwords\.current,/);
    const bookmarks = readFileSync(resolve(SRC, "f2/BookmarksEditor.tsx"), "utf8");
    expect(bookmarks).toContain("useWorkerDoc(file, passwords)");
    expect(bookmarks).toContain('askWorker<{ items: Bookmark[] }>("__bookmarks", file, {}, passwords)');
    expect(bookmarks).toContain("() => undefined, passwords)");
    // copiar-de-pdf analiza en el servidor: sube una copia sin contraseña hecha en el navegador, nunca la contraseña.
    const copy = readFileSync(resolve(SRC, "f2/CopyView.tsx"), "utf8");
    expect(copy).toContain("useWorkerDoc(file, passwords)");
    expect(copy).toContain('askWorker<{ bytes: Uint8Array }>("__unlock", source, {}, passwords)');
    expect(copy.match(/runServerJob\(/g)).toHaveLength(2);
    expect(copy.match(/\[await uploadable\((source|file)\)\]/g)).toHaveLength(2);
    for (const text of [board, bookmarks, copy]) {
      expect(text).not.toMatch(/localStorage|sessionStorage|rememberOptions|writeStore/);
    }
  });
});
