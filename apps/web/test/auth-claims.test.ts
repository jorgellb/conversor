// El JWT que lee la API, con Better Auth de verdad (memoria en lugar de Postgres): lleva cuándo se entró, y ni pedir otro
// JWT ni que Better Auth alargue la sesión lo ponen al día (la API borra la cuenta solo si hace menos de 24 h).
import { betterAuth } from "better-auth";
import { memoryAdapter } from "better-auth/adapters/memory";
import { jwt } from "better-auth/plugins";
import { describe, expect, it } from "vitest";

import { deletionFailure } from "../src/lib/account";
import { ApiError } from "../src/lib/api-client";
import { jwtClaims } from "../src/lib/auth-claims";

import en from "../messages/en.json";
import es from "../messages/es.json";

const BASE = "http://localhost:3000";
const DAY = 86_400_000;

interface SessionRow {
  createdAt: Date;
  updatedAt: Date;
  expiresAt: Date;
}
const db: Record<string, never[]> = { user: [], session: [], account: [], verification: [], jwks: [] };
const auth = betterAuth({
  baseURL: BASE,
  secret: "secreto-de-prueba-de-al-menos-32-caracteres", // solo para esta instancia en memoria
  trustedOrigins: [BASE],
  database: memoryAdapter(db),
  emailAndPassword: { enabled: true },
  plugins: [jwt({ jwt: { issuer: BASE, audience: BASE, expirationTime: "15m", definePayload: jwtClaims } })],
});

let cookie = "";
async function call(path: string, body?: object) {
  const res = await auth.handler(
    new Request(`${BASE}/api/auth${path}`, {
      method: body ? "POST" : "GET",
      headers: { "content-type": "application/json", origin: BASE, cookie },
      body: body ? JSON.stringify(body) : undefined,
    }),
  );
  const set = res.headers.getSetCookie().map((c) => c.split(";")[0]);
  if (set.length) cookie = set.join("; ");
  return res;
}
async function claims(): Promise<Record<string, unknown>> {
  const { token } = (await (await call("/token")).json()) as { token: string };
  return JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString());
}

describe("JWT para la API", () => {
  it("lleva cuándo se entró, y no se renueva con el JWT ni con la sesión", async () => {
    const email = "ana@ejemplo.test";
    expect((await call("/sign-up/email", { email, password: "contrasena-larga", name: "Ana" })).status).toBe(200);
    const fresh = await claims();
    expect(fresh).toMatchObject({ email, email_verified: false, role: "user", iss: BASE, aud: BASE });
    expect(Math.abs(Number(fresh.auth_time) - Date.now() / 1000)).toBeLessThan(10);

    // Se entró hace dos días y a la sesión le toca alargarse (Better Auth lo hace al usarla, cada día).
    const row = (db.session as unknown as SessionRow[])[0];
    const entered = new Date(Date.now() - 2 * DAY);
    Object.assign(row, { createdAt: entered, updatedAt: entered, expiresAt: new Date(Date.now() + 5 * DAY) });
    const later = await claims();
    expect(later.auth_time).toBe(Math.floor(entered.getTime() / 1000));
    expect(Number(later.iat)).toBeGreaterThan(Number(later.auth_time) + 86_400);
    await call("/get-session");
    const renewed = (db.session as unknown as SessionRow[])[0];
    expect(renewed.expiresAt.getTime()).toBeGreaterThan(Date.now() + 6 * DAY);
    expect((await claims()).auth_time).toBe(Math.floor(entered.getTime() / 1000));
  });

  it("si la API pide volver a entrar para borrar la cuenta, se dice con el texto de siempre", () => {
    expect(deletionFailure(new ApiError("REAUTH_REQUIRED", "", 403))).toBe("stale");
    expect(deletionFailure(new ApiError("INTERNAL", "", 500))).toBe("error");
    expect(deletionFailure(new Error("no-session"))).toBe("error");
    expect(deletionFailure(null)).toBe("error");
    for (const messages of [es, en]) expect(messages.errors.REAUTH_REQUIRED).toBe(messages.account.deleteStale);
  });
});
