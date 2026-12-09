// Los avisos de seguridad con Better Auth de verdad (memoria en lugar de Postgres) y peticiones HTTP como las del
// navegador: comprueba que los ganchos reciben lo que `auth-notices.ts` espera y que solo avisan cuando lo hecho vale.
import { betterAuth } from "better-auth";
import { memoryAdapter } from "better-auth/adapters/memory";
import { createAuthMiddleware } from "better-auth/api";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Mail } from "../src/lib/auth-mails";
import { noticeAfterRequest, noticeAfterUserUpdate } from "../src/lib/auth-notices";

const BASE = "http://localhost:3000";
const send = vi.fn<(to: string, mail: Mail) => void>();
/** Enlaces de los correos de Better Auth (verificación, cambio de correo), por destinatario. */
const links = new Map<string, string>();

const auth = betterAuth({
  baseURL: BASE,
  secret: "secreto-de-prueba-de-al-menos-32-caracteres", // solo para esta instancia en memoria
  trustedOrigins: [BASE],
  database: memoryAdapter({ user: [], session: [], account: [], verification: [] }),
  emailAndPassword: { enabled: true, requireEmailVerification: true, minPasswordLength: 10 },
  emailVerification: {
    sendOnSignUp: true,
    autoSignInAfterVerification: true,
    sendVerificationEmail: async ({ user, url }) => void links.set(user.email, url),
  },
  user: {
    changeEmail: {
      enabled: true,
      sendChangeEmailConfirmation: async ({ user, url }) => void links.set(user.email, url),
    },
  },
  hooks: { after: createAuthMiddleware(async (ctx) => noticeAfterRequest(ctx, send)) },
  databaseHooks: { user: { update: { after: async (user, ctx) => noticeAfterUserUpdate(user, ctx, send) } } },
});

let cookie = "";
async function call(path: string, body?: object, referer = `${BASE}/es/cuenta`) {
  const res = await auth.handler(
    new Request(path.startsWith("http") ? path : `${BASE}/api/auth${path}`, {
      method: body ? "POST" : "GET",
      headers: { "content-type": "application/json", origin: BASE, referer, cookie },
      body: body ? JSON.stringify(body) : undefined,
      redirect: "manual",
    }),
  );
  const set = res.headers.getSetCookie().map((c) => c.split(";")[0]);
  if (set.length) cookie = set.join("; ");
  return res;
}

let n = 0;
async function account(): Promise<string> {
  const email = `ana${++n}@ejemplo.test`;
  cookie = "";
  expect((await call("/sign-up/email", { email, password: "contrasena-larga", name: "Ana" })).status).toBe(200);
  await call(links.get(email)!); // confirma el correo y entra
  send.mockClear();
  return email;
}

beforeEach(() => send.mockClear());

describe("avisos de seguridad con Better Auth", () => {
  it("contraseña cambiada desde el perfil: un aviso si sale bien, ninguno si la actual no es correcta", async () => {
    const email = await account();
    const wrong = await call("/change-password", { currentPassword: "no-es-la-buena", newPassword: "otra-larga-1" });
    expect(wrong.status).toBe(400);
    expect(send).not.toHaveBeenCalled();

    const res = await call("/change-password", { currentPassword: "contrasena-larga", newPassword: "otra-larga-1" });
    expect(res.status).toBe(200);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send.mock.calls[0][0]).toBe(email);
    expect(send.mock.calls[0][1].subject).toContain("se ha cambiado tu contraseña");
    expect(send.mock.calls[0][1].text).toContain("siguen abiertas");

    send.mockClear();
    await call(
      "/change-password",
      { currentPassword: "otra-larga-1", newPassword: "tercera-larga", revokeOtherSessions: true },
      `${BASE}/en/account`,
    );
    expect(send).toHaveBeenCalledTimes(1);
    expect(send.mock.calls[0][1].text).toContain("your other sessions have been closed");
  });

  it("cambio de correo: aviso a la dirección antigua solo al confirmar la nueva, y una sola vez", async () => {
    const old = await account();
    const nueva = `nueva${n}@otro.test`;
    expect((await call("/change-email", { newEmail: nueva, callbackURL: "/en/account?correo=1#perfil" })).status).toBe(
      200,
    );
    await call(links.get(old)!); // acepta desde la dirección de siempre: manda el enlace a la nueva
    expect(send).not.toHaveBeenCalled();

    const confirm = links.get(nueva)!;
    const res = await call(confirm);
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/en/account?correo=1#perfil");
    expect(send).toHaveBeenCalledTimes(1);
    const [to, mail] = send.mock.calls[0];
    expect(to).toBe(old);
    expect(mail.subject).toContain("your account email has been changed");
    expect(mail.text).toContain(`n•••@otro.test`);
    expect(mail.text).not.toContain(nueva);

    // El mismo enlace otra vez ya no vale (el correo de la cuenta ya no es el del token): ni cambio ni aviso.
    send.mockClear();
    const again = await call(confirm);
    expect(again.headers.get("location")).toContain("error=");
    expect(send).not.toHaveBeenCalled();
  });
});
