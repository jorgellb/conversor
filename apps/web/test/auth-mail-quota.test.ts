// Cupo por destinatario de los correos de autenticación (D-341, b): con Better Auth de verdad (memoria en lugar de
// Postgres), pasado el cupo no sale el correo y la respuesta es la misma que si hubiera salido.
import { readFileSync } from "node:fs";

import { betterAuth } from "better-auth";
import { memoryAdapter } from "better-auth/adapters/memory";
import { magicLink } from "better-auth/plugins";
import pg from "pg";
import { afterAll, beforeEach, describe, expect, it, vi } from "vitest";

import {
  AUTH_MAIL_WINDOWS,
  authMailer,
  memoryQuotaStore,
  normalizeRecipient,
  pgQuotaStore,
  recipientKey,
  type QuotaStore,
} from "../src/lib/auth-mail-quota";
import type { Mail } from "../src/lib/mail-template";
import { AUTH_EXTRA_TABLES, AUTH_MAIL_QUOTA_TABLE } from "../scripts/auth-tables.mjs";

const SECRET = "secreto-de-prueba-de-al-menos-32-caracteres"; // solo para estas instancias en memoria
const HOUR = 3_600_000;
const mail = (subject: string): Mail => ({ subject, text: subject, html: `<p>${subject}</p>` });

describe("dirección normalizada", () => {
  it("cuenta como una sola las variantes que llegan al mismo buzón", () => {
    expect(normalizeRecipient("  Ana@Ejemplo.TEST ")).toBe("ana@ejemplo.test");
    expect(normalizeRecipient("ana+1@ejemplo.test")).toBe("ana@ejemplo.test");
    expect(normalizeRecipient("a.n.a+x@googlemail.com")).toBe("ana@gmail.com");
    expect(normalizeRecipient("a.na@ejemplo.test")).toBe("a.na@ejemplo.test"); // fuera de Gmail los puntos cuentan
    expect(recipientKey("ANA+2@ejemplo.test", SECRET)).toBe(recipientKey("ana@ejemplo.test", SECRET));
    expect(recipientKey("ana@ejemplo.test", SECRET)).not.toContain("ana");
  });
});

describe("authMailer", () => {
  let clock = Date.UTC(2026, 11, 9, 10, 0, 0);
  const send = vi.fn<(to: string, mail: Mail) => Promise<void>>(async () => {});
  beforeEach(() => {
    send.mockClear();
    clock = Date.UTC(2026, 11, 9, 10, 0, 0);
    vi.spyOn(console, "warn").mockImplementation(() => {});
  });

  it("5 por hora y 10 por día por dirección; las demás direcciones no se ven afectadas", async () => {
    const sendLimited = authMailer({ store: memoryQuotaStore(), send, secret: SECRET, now: () => clock });
    for (let i = 0; i < 7; i++) await sendLimited(i % 2 ? `ana+${i}@ejemplo.test` : "ana@ejemplo.test", mail("a"));
    expect(send).toHaveBeenCalledTimes(5);
    await sendLimited("otra@ejemplo.test", mail("b"));
    expect(send).toHaveBeenCalledTimes(6);
    expect(console.warn).toHaveBeenCalledWith(expect.stringContaining("cupo por destinatario"));
    expect(JSON.stringify(vi.mocked(console.warn).mock.calls)).not.toContain("ana");

    // La hora siguiente vuelve a haber, hasta llegar a 10 en el día (los intentos bloqueados también cuentan).
    send.mockClear();
    clock += HOUR;
    for (let i = 0; i < 5; i++) await sendLimited("ana@ejemplo.test", mail("a"));
    expect(send).toHaveBeenCalledTimes(3);
    clock += HOUR;
    await sendLimited("ana@ejemplo.test", mail("a"));
    expect(send).toHaveBeenCalledTimes(3);
    clock += 24 * HOUR;
    await sendLimited("ana@ejemplo.test", mail("a"));
    expect(send).toHaveBeenCalledTimes(4);
  });

  it("si el almacén del cupo falla, envía", async () => {
    const broken: QuotaStore = { hit: async () => Promise.reject(new Error("sin base de datos")) };
    await authMailer({ store: broken, send, secret: SECRET })("ana@ejemplo.test", mail("a"));
    expect(send).toHaveBeenCalledTimes(1);
  });
});

describe("con Better Auth", () => {
  const BASE = "http://localhost:3000";
  const sent: string[] = [];
  const sendLimited = authMailer({
    store: memoryQuotaStore(),
    secret: SECRET,
    send: async (to) => void sent.push(to),
  });
  const auth = betterAuth({
    baseURL: BASE,
    secret: SECRET,
    trustedOrigins: [BASE],
    database: memoryAdapter({ user: [], session: [], account: [], verification: [] }),
    emailAndPassword: {
      enabled: true,
      requireEmailVerification: true,
      minPasswordLength: 10,
      sendResetPassword: async ({ user, url }) => sendLimited(user.email, mail(url)),
      onExistingUserSignUp: async ({ user }) => sendLimited(user.email, mail("ya tienes cuenta")),
    },
    emailVerification: {
      sendOnSignUp: true,
      sendVerificationEmail: async ({ user, url }) => sendLimited(user.email, mail(url)),
    },
    plugins: [magicLink({ sendMagicLink: async ({ email, url }) => sendLimited(email, mail(url)) })],
  });

  async function call(path: string, body: object) {
    const res = await auth.handler(
      new Request(`${BASE}/api/auth${path}`, {
        method: "POST",
        headers: { "content-type": "application/json", origin: BASE },
        body: JSON.stringify(body),
      }),
    );
    return { status: res.status, body: await res.text() };
  }
  // Better Auth puede mandar los correos sin esperar (`runInBackgroundOrAwait`): que terminen antes de contar.
  const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

  beforeEach(() => {
    sent.length = 0;
    vi.spyOn(console, "warn").mockImplementation(() => {});
  });

  it("enlace mágico: el sexto en una hora no sale y la respuesta no cambia", async () => {
    const answers = [];
    for (let i = 0; i < 8; i++) answers.push(await call("/sign-in/magic-link", { email: "victima@ejemplo.test" }));
    await settle();
    expect(sent).toEqual(Array(AUTH_MAIL_WINDOWS[0].max).fill("victima@ejemplo.test"));
    expect(new Set(answers.map((a) => JSON.stringify(a))).size).toBe(1);
    expect(answers[0].status).toBe(200);
  });

  it("registro con un correo que ya tiene cuenta y recuperar la contraseña comparten el cupo de la dirección", async () => {
    const email = "con-cuenta@ejemplo.test";
    const first = await call("/sign-up/email", { email, password: "contrasena-larga", name: "Ana" });
    expect(first.status).toBe(200);
    const answers = { signUp: [] as string[], reset: [] as string[] };
    for (let i = 0; i < 4; i++) {
      const dup = await call("/sign-up/email", { email, password: "otra-contrasena", name: "X" });
      answers.signUp.push(`${dup.status} ${dup.body.replace(/"(id|createdAt|updatedAt|token)":[^,}]*/g, "")}`);
      const reset = await call("/request-password-reset", { email, redirectTo: "/es/cuenta" });
      answers.reset.push(`${reset.status} ${reset.body}`);
    }
    await settle();
    // Verificación del registro + 4 avisos de cuenta existente + 4 enlaces de recuperación = 9 intentos; salen 5.
    expect(sent).toHaveLength(5);
    expect(new Set(answers.signUp).size).toBe(1);
    expect(new Set(answers.reset).size).toBe(1);
  });
});

describe("auth.ts", () => {
  const source = readFileSync(new URL("../src/lib/auth.ts", import.meta.url), "utf8");
  /** El cuerpo de `nombre: async (…) => { … }`, hasta la línea que lo cierra. */
  const callback = (name: string) => new RegExp(`${name}: async[\\s\\S]*?\\n\\s*\\},`).exec(source)?.[0] ?? "";

  it("los correos que cualquiera puede pedir pasan por el cupo; los avisos de lo ya hecho, no", () => {
    expect(source).not.toMatch(/\bsendMail\(/);
    for (const hook of [
      "sendResetPassword",
      "onExistingUserSignUp",
      "sendVerificationEmail",
      "sendChangeEmailConfirmation",
      "sendMagicLink",
    ]) {
      expect(callback(hook), hook).toContain("sendLimited(");
    }
    for (const notice of ["onPasswordReset", "afterDelete"]) {
      expect(callback(notice), notice).toContain("sendNotice(");
    }
  });
});

describe("tabla del cupo", () => {
  it("la crea la migración (migrateauth), no la web al primer uso", () => {
    expect(AUTH_EXTRA_TABLES).toContain(AUTH_MAIL_QUOTA_TABLE);
    expect(AUTH_MAIL_QUOTA_TABLE).toMatch(/^CREATE TABLE IF NOT EXISTS auth_mail_quota \(/);
    // Las columnas y la clave que usa la suma atómica (ON CONFLICT) del almacén.
    for (const column of ["key text", "seconds integer", "window_start timestamptz", "count integer"])
      expect(AUTH_MAIL_QUOTA_TABLE).toContain(column);
    expect(AUTH_MAIL_QUOTA_TABLE).toContain("PRIMARY KEY (key, seconds, window_start)");
    const store = readFileSync(new URL("../src/lib/auth-mail-quota.ts", import.meta.url), "utf-8");
    expect(store).toContain("ON CONFLICT (key, seconds, window_start)");
    expect(store).not.toMatch(/CREATE TABLE/i);
    const migrate = readFileSync(new URL("../scripts/migrate-auth.mjs", import.meta.url), "utf-8");
    expect(migrate).toContain('from "./auth-tables.mjs"');
    expect(migrate).toMatch(/for \(const sql of AUTH_EXTRA_TABLES\) await pool\.query\(sql\)/);
    // La imagen lleva el archivo junto al script, que lo importa por ruta relativa.
    const dockerfile = readFileSync(new URL("../Dockerfile", import.meta.url), "utf-8");
    expect(dockerfile).toMatch(
      /COPY .*apps\/web\/scripts\/migrate-auth\.mjs apps\/web\/scripts\/auth-tables\.mjs \.\/migrate\//,
    );
  });
});

// Con Postgres de verdad solo si se da AUTH_TEST_DATABASE_URL (la CI de la web no tiene base de datos).
const PG_URL = process.env.AUTH_TEST_DATABASE_URL;
describe.skipIf(!PG_URL)("pgQuotaStore", () => {
  const pool = new pg.Pool({ connectionString: PG_URL, max: 4 });
  afterAll(async () => {
    await pool.query("DROP TABLE IF EXISTS auth_mail_quota");
    await pool.end();
  });

  it("sin la tabla falla (y el correo sale igual, ver authMailer); con la de la migración, se repite sin cambiar nada", async () => {
    await pool.query("DROP TABLE IF EXISTS auth_mail_quota");
    await expect(pgQuotaStore(pool).hit("sin-tabla", AUTH_MAIL_WINDOWS, Date.now())).rejects.toThrow();
    for (const sql of AUTH_EXTRA_TABLES) await pool.query(sql);
    for (const sql of AUTH_EXTRA_TABLES) await pool.query(sql);
  });

  it("suma de forma atómica por ventana y borra lo de hace más de dos días", async () => {
    await pool.query("DROP TABLE IF EXISTS auth_mail_quota");
    for (const sql of AUTH_EXTRA_TABLES) await pool.query(sql);
    const store = pgQuotaStore(pool);
    const now = Date.UTC(2026, 11, 9, 10, 30, 0);
    const key = `prueba-${now}`;
    const all = await Promise.all(Array.from({ length: 6 }, () => store.hit(key, AUTH_MAIL_WINDOWS, now)));
    expect(all.map((c) => c[0]).sort((a, b) => a - b)).toEqual([1, 2, 3, 4, 5, 6]);
    expect(await store.hit(key, AUTH_MAIL_WINDOWS, now + HOUR)).toEqual([1, 7]);
    expect(await store.hit(`${key}-otra`, AUTH_MAIL_WINDOWS, now)).toEqual([1, 1]);
    // Una fila de hace tres días desaparece con la limpieza (la primera llamada de una instancia nueva la hace).
    await pool.query(
      "INSERT INTO auth_mail_quota (key, seconds, window_start, count) VALUES ('vieja', 3600, now() - interval '3 days', 1)",
    );
    await pgQuotaStore(pool).hit(key, AUTH_MAIL_WINDOWS, Date.now());
    const { rows } = await pool.query("SELECT count(*)::int AS n FROM auth_mail_quota WHERE key = 'vieja'");
    expect(rows[0].n).toBe(0);
  });
});
