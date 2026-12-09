import { APIError } from "better-auth/api";
import { describe, expect, it, vi } from "vitest";

import {
  accountDeletedMail,
  changeEmailMail,
  emailChangedMail,
  existingAccountMail,
  localeOfLink,
  localeOfReferer,
  magicMail,
  maskEmail,
  passwordChangedMail,
  resetMail,
  verifyMail,
  type Mail,
} from "../src/lib/auth-mails";
import { noticeAfterRequest, noticeAfterUserUpdate, type AfterRequest } from "../src/lib/auth-notices";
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
        passwordChangedMail(locale, { sessionsClosed: false }),
        emailChangedMail(locale, "nuevo@ejemplo.test"),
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

describe("avisos de seguridad sin gancho propio en Better Auth", () => {
  const profile = (locale: "es" | "en") => `http://localhost:3000/${locale === "es" ? "es/cuenta" : "en/account"}`;
  /** Contexto de `hooks.after` tras `/change-password`, como lo deja Better Auth. */
  const afterChange = (returned: unknown, { revokeOtherSessions = false, locale = "es" as "es" | "en" } = {}) =>
    ({
      path: "/change-password",
      body: { currentPassword: "vieja-contrasena", newPassword: "nueva-contrasena", revokeOtherSessions },
      headers: new Headers({ referer: profile(locale) }),
      request: new Request("http://localhost:3000/api/auth/change-password", {
        method: "POST",
        headers: { referer: profile(locale) },
      }),
      context: { returned },
    }) satisfies AfterRequest;
  const ok = (token: string | null = null) => ({ token, user: { id: "u1", email: "ana@ejemplo.test" } });

  it("enmascara la dirección nueva", () => {
    expect(maskEmail("jorge@ejemplo.com")).toBe("j•••@ejemplo.com");
    expect(maskEmail("ñ@e.test")).toBe("ñ•••@e.test");
    expect(maskEmail("sin-arroba")).toBe("•••");
    expect(maskEmail("@e.test")).toBe("•••");
  });

  it("contraseña cambiada desde el perfil: avisa solo si Better Auth respondió bien", () => {
    const send = vi.fn();
    noticeAfterRequest(afterChange(ok()), send);
    expect(send).toHaveBeenCalledTimes(1);
    const [to, mail] = send.mock.calls[0] as [string, Mail];
    expect(to).toBe("ana@ejemplo.test");
    expect(mail.subject).toContain("se ha cambiado tu contraseña");
    expect(mail.text).toContain("Tus otras sesiones siguen abiertas");
    expect(mail.text).not.toContain("se han cerrado");
    check(mail, "es");

    send.mockClear();
    noticeAfterRequest(afterChange(APIError.from("BAD_REQUEST", { code: "INVALID_PASSWORD", message: "x" })), send);
    noticeAfterRequest(afterChange(new APIError("UNAUTHORIZED")), send);
    noticeAfterRequest(afterChange(undefined), send);
    noticeAfterRequest({ ...afterChange(ok()), path: "/update-user" }, send);
    noticeAfterRequest({ ...afterChange(ok()), path: "/reset-password" }, send); // ya avisa `onPasswordReset`
    expect(send).not.toHaveBeenCalled();
  });

  it("dice que se han cerrado las demás sesiones solo si se pidió, y en el idioma del perfil", () => {
    const send = vi.fn();
    noticeAfterRequest(afterChange(ok("nuevo-token"), { revokeOtherSessions: true, locale: "en" }), send);
    const [, mail] = send.mock.calls[0] as [string, Mail];
    expect(mail.subject).toContain("your password has been changed");
    expect(mail.text).toContain("your other sessions have been closed");
    check(mail, "en");
  });

  /** Contexto de la petición a `/verify-email` cuando Better Auth guarda el correo nuevo. */
  const verifying = (payload: object, back = "/es/cuenta?correo=1#perfil") => ({
    path: "/verify-email",
    query: { token: jwt(payload), callbackURL: back },
    headers: new Headers(),
  });
  const change = { email: "ana@ejemplo.test", updateTo: "otra@nuevo.test", requestType: "change-email-verification" };

  it("cambio de correo terminado: avisa a la dirección antigua, con la nueva enmascarada", () => {
    for (const [locale, back] of [
      ["es", "/es/cuenta?correo=1#perfil"],
      ["en", "/en/account?correo=1#perfil"],
    ] as const) {
      const send = vi.fn();
      noticeAfterUserUpdate({ email: "otra@nuevo.test" }, verifying(change, back), send);
      expect(send).toHaveBeenCalledTimes(1);
      const [to, mail] = send.mock.calls[0] as [string, Mail];
      expect(to).toBe("ana@ejemplo.test");
      expect(mail.text).toContain("o•••@nuevo.test");
      expect(mail.text).not.toContain("otra@nuevo.test");
      expect(mail.html).not.toContain("otra@nuevo.test");
      expect(mail.text).toContain(`/${locale}/${locale === "es" ? "contacto" : "contact"}`);
      check(mail, locale);
    }
  });

  it("no avisa del cambio de correo en ningún otro caso", () => {
    const send = vi.fn();
    const user = { email: "otra@nuevo.test" };
    // Primer paso (aceptar desde el correo de siempre): aún no ha cambiado nada.
    noticeAfterUserUpdate(user, verifying({ ...change, requestType: "change-email-confirmation" }), send);
    // Verificación normal de una cuenta nueva.
    noticeAfterUserUpdate(user, verifying({ email: "otra@nuevo.test" }), send);
    // Lo guardado no es la dirección del token, o no ha cambiado.
    noticeAfterUserUpdate({ email: "tercera@nuevo.test" }, verifying(change), send);
    noticeAfterUserUpdate(user, verifying({ ...change, email: "otra@nuevo.test" }), send);
    // Otras rutas que actualizan el usuario, sin contexto o con un token que no es un JWT.
    noticeAfterUserUpdate(user, { ...verifying(change), path: "/update-user" }, send);
    noticeAfterUserUpdate(user, null, send);
    noticeAfterUserUpdate(user, { path: "/verify-email", query: { token: "no-es-un-jwt" } }, send);
    expect(send).not.toHaveBeenCalled();
  });

  it("si componer el aviso falla, no rompe la petición", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const send = vi.fn(() => {
      throw new Error("SMTP");
    });
    expect(() => noticeAfterRequest(afterChange(ok()), send)).not.toThrow();
    expect(warn).toHaveBeenCalledTimes(1);
    warn.mockRestore();
  });
});
