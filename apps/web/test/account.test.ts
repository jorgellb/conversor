import { describe, expect, it } from "vitest";

import { available, niceMax, parseDevice, timeLeft, viewOfHash, type JobRow } from "../src/lib/account";
import { changeEmailMail } from "../src/lib/auth-mails";
import { merge } from "../src/lib/prefs-sync";
import { shouldResume } from "../src/lib/server-job";

import en from "../messages/en.json";
import es from "../messages/es.json";

describe("panel de la cuenta (D-279)", () => {
  it("los enlaces de la página anterior llevan a su vista", () => {
    expect(viewOfHash("#facturas")).toBe("compras");
    expect(viewOfHash("#invoices")).toBe("compras"); // recibos en inglés enviados antes de D-306
    expect(viewOfHash("#historial")).toBe("archivos");
    expect(viewOfHash("#perfil")).toBe("perfil");
    expect(viewOfHash("")).toBe("resumen");
    expect(viewOfHash("#otra-cosa")).toBe("resumen");
  });

  it("dice el tiempo que queda sin ceros de más", () => {
    const now = Date.parse("2026-11-29T10:00:00Z");
    expect(timeLeft("2026-11-29T13:20:00Z", now)).toBe("3 h 20 min");
    expect(timeLeft("2026-11-29T11:00:00Z", now)).toBe("1 h");
    expect(timeLeft("2026-11-29T10:00:20Z", now)).toBe("1 min");
    expect(timeLeft("2026-12-02T12:00:00Z", now)).toBe("3 d 2 h");
    expect(timeLeft("2026-11-29T09:00:00Z", now)).toBe("");
  });

  it("reconoce el navegador y el sistema", () => {
    expect(
      parseDevice(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36 Edg/140.0",
      ),
    ).toEqual({ browser: "Edge", os: "Windows" });
    expect(
      parseDevice(
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
      ),
    ).toEqual({ browser: "Safari", os: "iOS" });
    expect(
      parseDevice(
        "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36",
      ),
    ).toEqual({ browser: "Chrome", os: "Android" });
    expect(parseDevice("Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0")).toEqual({
      browser: "Firefox",
      os: "Linux",
    });
    expect(parseDevice(null)).toEqual({ browser: "", os: "" });
  });

  it("el eje acaba en un número redondo", () => {
    expect([1, 4, 5, 9, 11, 37, 250].map(niceMax)).toEqual([4, 4, 5, 10, 20, 40, 400]);
  });

  it("solo se ofrece descargar lo que sigue guardado", () => {
    const now = Date.now();
    const job = {
      status: "succeeded",
      outputs: [{}],
      expires_at: new Date(now + 1000).toISOString(),
    } as unknown as JobRow;
    expect(available(job, now)).toBe(true);
    expect(available({ ...job, expires_at: new Date(now - 1000).toISOString() }, now)).toBe(false);
    expect(available({ ...job, outputs: [] }, now)).toBe(false);
    expect(available({ ...job, status: "failed" }, now)).toBe(false);
  });

  it("al entrar por primera vez se juntan las favoritas sin repetir", () => {
    expect(merge(["a", "b"], ["b", "c"], 10)).toEqual(["a", "b", "c"]);
    expect(merge(["a", "b"], ["c"], 2)).toEqual(["a", "b"]);
  });

  it("una tarea terminada solo vuelve al recargar; una en marcha, siempre", () => {
    const at = Date.now();
    expect(shouldResume({ id: "1", at }, false)).toBe(true);
    expect(shouldResume({ id: "1", at, done: true }, false)).toBe(false);
    expect(shouldResume({ id: "1", at, done: true }, true)).toBe(true);
    expect(shouldResume(null, true)).toBe(false);
  });

  it("el cambio de correo dice a qué dirección y en el idioma de la página", () => {
    const link = (page: string) =>
      `https://x.test/api/auth/verify-email?token=t&callbackURL=${encodeURIComponent(page)}`;
    expect(changeEmailMail(link("/en/account?correo=1#perfil"), "new@x.test").text).toContain("to new@x.test");
    expect(changeEmailMail(link("/es/cuenta?correo=1#perfil"), "nuevo@x.test").subject).toContain(
      "confirma el cambio de correo",
    );
  });

  it("los dos idiomas tienen los mismos textos", () => {
    const keys = (o: object, pre = ""): string[] =>
      Object.entries(o).flatMap(([k, v]) => (typeof v === "object" && v ? keys(v, `${pre}${k}.`) : [`${pre}${k}`]));
    expect(keys(en.account).sort()).toEqual(keys(es.account).sort());
  });
});
