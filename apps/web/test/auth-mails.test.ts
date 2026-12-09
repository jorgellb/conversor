import { describe, expect, it } from "vitest";

import { existingAccountMail, localeOfLink, magicMail, resetMail, verifyMail } from "../src/lib/auth-mails";

const link = (back: string) =>
  `http://localhost:3000/api/auth/verify-email?token=abc&callbackURL=${encodeURIComponent(back)}`;

describe("correos de la cuenta (D-277)", () => {
  it("toma el idioma de la página a la que se vuelve", () => {
    expect(localeOfLink(link("/en/account"))).toBe("en");
    expect(localeOfLink(link("http://localhost:3000/en/pass?volver=/en"))).toBe("en");
    expect(localeOfLink(link("/es/cuenta"))).toBe("es");
    expect(localeOfLink(link("/english"))).toBe("es");
    expect(localeOfLink("no es un enlace")).toBe("es");
  });

  it("escribe cada correo en su idioma y con el enlace", () => {
    expect(verifyMail(link("/en/account")).subject).toContain("confirm your email");
    expect(verifyMail(link("/es/cuenta")).text).toContain(link("/es/cuenta"));
    expect(magicMail(link("/es/cuenta")).subject).toContain("tu enlace para entrar");
    expect(existingAccountMail("en").text).toContain("/en/forgot-password");
  });

  it("el token de la contraseña nueva va en el fragmento, no en la consulta", () => {
    const es = resetMail(
      `http://localhost:3000/api/auth/reset-password/tok?callbackURL=${encodeURIComponent("/es/nueva-contrasena")}`,
      "tok",
    );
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
