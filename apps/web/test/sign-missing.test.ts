import { describe, expect, it } from "vitest";

import { missingToSign } from "../src/lib/sign-missing";

describe("missingToSign", () => {
  it("dice todo lo que falta, en el orden de la página", () => {
    expect(missingToSign({ code: "", hasSignature: false, consent: false })).toEqual(["code", "signature", "consent"]);
  });

  it("un código a medias sigue faltando", () => {
    expect(missingToSign({ code: "12345", hasSignature: true, consent: true })).toEqual(["code"]);
  });

  it("con las seis cifras, la firma y la casilla no falta nada", () => {
    expect(missingToSign({ code: "123456", hasSignature: true, consent: true })).toEqual([]);
  });

  it("solo la casilla", () => {
    expect(missingToSign({ code: "123456", hasSignature: true, consent: false })).toEqual(["consent"]);
  });
});
