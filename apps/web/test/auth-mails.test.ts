import { describe, expect, it } from "vitest";

import {
  accountDeletedMail,
  changeEmailMail,
  existingAccountMail,
  localeOfLink,
  localeOfReferer,
  magicMail,
  passwordChangedMail,
  resetMail,
  verifyMail,
  type Mail,
} from "../src/lib/auth-mails";
import { mailFrom } from "../src/lib/mail";
import { compose, escapeHtml, headerValue } from "../src/lib/mail-template";

const link = (back: string) =>
  `http://localhost:3000/api/auth/verify-email?token=abc&callbackURL=${encodeURIComponent(back)}`;
const resetLink = (back: string) =>
  `http://localhost:3000/api/auth/reset-password/tok?callbackURL=${encodeURIComponent(back)}`;
/** Un JWT de verificación como los de Better Auth (solo importa la carga). */
const jwt = (payload: object) => `e30.${Buffer.from(JSON.stringify(payload)).toString("base64url")}.firma`;

/** Lo común a todos: idioma, texto plano completo, HTML con los mismos enlaces y sin nada sin escapar. */
function check(mail: Mail, locale: "es" | "en") {
  expect(mail.subject).not.toMatch(/\n/);
  expect(mail.html).toContain(`<html lang="${locale}">`);
  expect(mail.html).toContain('<meta name="color-scheme" content="light dark">');
  expect(mail.text).toMatch(new RegExp(`-- \\n[^\\n]+\\nhttp://localhost:3000/${locale}\\n$`));
  for (const [, href] of mail.html.matchAll(/href="([^"]+)"/g)) {
    expect(mail.text).toContain(href.replace(/&amp;/g, "&"));
  }
  // Ni una palabra del otro idioma en lo que se repite en todos.
  expect(mail.text).not.toMatch(locale === "es" ? /\b(the|your|link)\b/i : /\b(el|tu|enlace)\b/i);
}

describe("correos de la cuenta (D-277)", () => {
  it("toma el idioma de la página a la que se vuelve", () => {
    expect(localeOfLink(link("/en/account"))).toBe("en");
    expect(localeOfLink(link("http://localhost:3000/en/pass?volver=/en"))).toBe("en");
    expect(localeOfLink(link("/es/cuenta"))).toBe("es");
    expect(localeOfLink(link("/english"))).toBe("es");
    expect(localeOfLink("no es un enlace")).toBe("es");
    expect(localeOfReferer("https://ejemplo.test/en/new-password")).toBe("en");
    expect(localeOfReferer("https://ejemplo.test/es/cuenta")).toBe("es");
    expect(localeOfReferer(null)).toBe("es");
  });

  it("escribe cada correo en su idioma y con el enlace", () => {
    expect(verifyMail(link("/en/account")).subject).toContain("confirm your email");
    expect(verifyMail(link("/es/cuenta")).text).toContain(link("/es/cuenta"));
    expect(magicMail(link("/es/cuenta")).subject).toContain("tu enlace para entrar");
    expect(existingAccountMail("en").text).toContain("/en/forgot-password");
  });

  it("cada correo, en español y en inglés, con texto plano y HTML", () => {
    for (const locale of ["es", "en"] as const) {
      const back = locale === "es" ? "/es/cuenta" : "/en/account";
      const all = [
        verifyMail(link(back)),
        verifyMail(link(back), jwt({ email: "a@b.c", updateTo: "nuevo@b.c" })),
        changeEmailMail(link(back), "nuevo@ejemplo.test"),
        magicMail(link(back)),
        resetMail(resetLink(locale === "es" ? "/es/nueva-contrasena" : "/en/new-password"), "tok"),
        passwordChangedMail(locale),
        accountDeletedMail(locale),
        existingAccountMail(locale),
      ];
      for (const mail of all) check(mail, locale);
      // El enlace de la acción es la primera dirección del texto (la e2e de servidor lo lee así en Mailpit).
      expect(/https?:\/\/\S+/.exec(all[0].text)![0]).toBe(link(back));
      expect(all[0].html).toContain(`href="${escapeHtml(link(back))}"`);
    }
  });

  it("dice hasta cuándo vale cada enlace, como Better Auth", () => {
    expect(verifyMail(link("/es/cuenta")).text).toContain("caduca en una hora");
    expect(changeEmailMail(link("/en/account"), "n@e.test").text).toContain("expires in one hour");
    expect(magicMail(link("/es/cuenta")).text).toContain("Caduca en 5 minutos");
    expect(resetMail(resetLink("/en/new-password"), "tok").text).toContain("expires in one hour");
  });

  it("distingue la confirmación de una dirección nueva", () => {
    const nueva = verifyMail(link("/es/cuenta"), jwt({ email: "a@b.c", updateTo: "n@b.c" }));
    expect(nueva.subject).toContain("confirma tu correo nuevo");
    expect(verifyMail(link("/es/cuenta"), jwt({ email: "a@b.c" })).subject).toMatch(/confirma tu correo$/);
    expect(verifyMail(link("/es/cuenta"), "no-es-un-jwt").subject).toMatch(/confirma tu correo$/);
  });

  it("escapa lo que escribe el usuario", () => {
    const evil = 'x"><img src=x onerror=alert(1)>@ejemplo.test';
    const mail = changeEmailMail(link("/es/cuenta"), evil);
    expect(mail.html).not.toContain("<img");
    expect(mail.html).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(mail.text).toContain(evil);
  });

  it("el token de la contraseña nueva va en el fragmento, no en la consulta", () => {
    const es = resetMail(resetLink("/es/nueva-contrasena"), "tok");
    const url = new URL(/https?:\/\/\S+/.exec(es.text)![0]);
    expect(url.pathname).toBe("/es/nueva-contrasena");
    expect(url.hash).toBe("#tok");
    expect(url.search).toBe("");
    expect(
      resetMail(`http://x/api/auth/reset-password/tok?callbackURL=${encodeURIComponent("/en/new-password")}`, "tok")
        .text,
    ).toContain("/en/new-password#tok");
  });
});

describe("plantilla de los correos", () => {
  it("cabeceras de una sola línea y remitente con nombre", () => {
    expect(headerValue("Hola\r\nBcc: otro@ejemplo.test")).toBe("Hola Bcc: otro@ejemplo.test");
    expect(compose("es", "Sitio", "https://e.test", "a\nb", []).subject).toBe("a b");
    expect(mailFrom("no-responder@ejemplo.test")).toEqual({
      name: expect.any(String),
      address: "no-responder@ejemplo.test",
    });
    expect(mailFrom("Otro <a@ejemplo.test>")).toBe("Otro <a@ejemplo.test>");
  });

  it("solo enlaza en las notas las direcciones que se le dan", () => {
    const mail = compose(
      "es",
      "Sitio",
      "https://e.test",
      "Asunto",
      [],
      [
        {
          kind: "note",
          text: "Escríbenos en https://e.test/es/contacto o en https://otra.test",
          links: ["https://e.test/es/contacto"],
        },
      ],
    );
    expect(mail.html).toContain('<a href="https://e.test/es/contacto"');
    expect(mail.html).not.toContain('href="https://otra.test"');
  });
});
