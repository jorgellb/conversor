// Cupo por destinatario de los correos de autenticación (D-341, b). Registrarse con un correo que ya tiene cuenta, el
// enlace mágico, recuperar la contraseña y el reenvío de la verificación mandan correo a la dirección que se escriba;
// el límite por IP de Better Auth no para a quien tiene muchas IP. Aquí se cuenta por dirección de destino: pasado el
// cupo no se envía y queda en el registro, y la respuesta es la misma que si se hubiera enviado (ni enumera cuentas ni
// revela el cupo).
//
// Los avisos de lo ya hecho (contraseña cambiada, cuenta borrada, correo cambiado; D-335 y D-338) no pasan por aquí: los
// dispara solo quien controla la cuenta, uno por acción, y si contaran, quien llenase el cupo de una dirección podría
// cambiar después la contraseña sin que el aviso llegara.
import { createHmac } from "node:crypto";

import type { Mail } from "./mail-template";

/** Ventanas fijas: como mucho `max` correos por dirección en cada tramo de `seconds`. */
export type QuotaWindow = { seconds: number; max: number };

/** 5 por hora y 10 por día: de sobra para registrarse, pedir otro enlace y recuperar la contraseña el mismo día. */
export const AUTH_MAIL_WINDOWS: QuotaWindow[] = [
  { seconds: 3600, max: 5 },
  { seconds: 86_400, max: 10 },
];

/** Suma un intento de `key` en cada ventana y devuelve la cuenta de cada una (en el mismo orden). */
export type QuotaStore = { hit(key: string, windows: QuotaWindow[], now: number): Promise<number[]> };

const GMAIL = new Set(["gmail.com", "googlemail.com"]);

/**
 * La dirección a la que de verdad llega el correo: en minúsculas, sin la etiqueta «+algo» (casi todos los proveedores la
 * entregan en el mismo buzón) y, en Gmail, sin puntos. Así `ana+1@`, `ana+2@`… cuentan como una sola.
 */
export function normalizeRecipient(email: string): string {
  const value = email.trim().toLowerCase();
  const at = value.lastIndexOf("@");
  if (at <= 0) return value;
  let local = value.slice(0, at).split("+")[0] || value.slice(0, at);
  let domain = value.slice(at + 1);
  if (GMAIL.has(domain)) {
    local = local.replaceAll(".", "");
    domain = "gmail.com";
  }
  return `${local}@${domain}`;
}

/** Clave del cupo: HMAC de la dirección normalizada, para no guardar direcciones en claro en otra tabla. */
export function recipientKey(email: string, secret: string): string {
  return createHmac("sha256", secret).update(normalizeRecipient(email)).digest("hex").slice(0, 32);
}

/** Inicio de la ventana de `seconds` en la que cae `now` (milisegundos), en segundos. */
const windowStart = (now: number, seconds: number) => Math.floor(now / 1000 / seconds) * seconds;

/** En memoria: para las pruebas y como referencia del de Postgres. */
export function memoryQuotaStore(): QuotaStore {
  const counts = new Map<string, number>();
  return {
    async hit(key, windows, now) {
      return windows.map(({ seconds }) => {
        const id = `${key}|${seconds}|${windowStart(now, seconds)}`;
        const n = (counts.get(id) ?? 0) + 1;
        counts.set(id, n);
        return n;
      });
    },
  };
}

/** Lo que se usa de `pg.Pool`. */
export type Queryable = { query(sql: string, values?: unknown[]): Promise<{ rows: Record<string, unknown>[] }> };

const CREATE = `CREATE TABLE IF NOT EXISTS auth_mail_quota (
  key text NOT NULL,
  seconds integer NOT NULL,
  window_start timestamptz NOT NULL,
  count integer NOT NULL,
  PRIMARY KEY (key, seconds, window_start)
)`;

// Una sola sentencia para todas las ventanas: el ON CONFLICT hace la suma atómica aunque lleguen varias a la vez.
const HIT = `INSERT INTO auth_mail_quota (key, seconds, window_start, count)
SELECT $1, w.seconds, to_timestamp(w.start), 1 FROM unnest($2::int[], $3::bigint[]) AS w(seconds, start)
ON CONFLICT (key, seconds, window_start) DO UPDATE SET count = auth_mail_quota.count + 1
RETURNING seconds, count`;

const PURGE = `DELETE FROM auth_mail_quota WHERE window_start < now() - interval '2 days'`;
const PURGE_EVERY_MS = 3_600_000;

/** En la base de datos de la web (la de Better Auth). La tabla se crea al primer uso; lo viejo se borra cada hora. */
export function pgQuotaStore(db: Queryable): QuotaStore {
  let ready: Promise<unknown> | null = null;
  let purgedAt = 0;
  return {
    async hit(key, windows, now) {
      ready ??= db.query(CREATE).catch((error: unknown) => {
        ready = null; // que lo intente la siguiente
        throw error;
      });
      await ready;
      if (now - purgedAt > PURGE_EVERY_MS) {
        purgedAt = now;
        await db.query(PURGE);
      }
      const seconds = windows.map((w) => w.seconds);
      const starts = windows.map((w) => windowStart(now, w.seconds));
      const { rows } = await db.query(HIT, [key, seconds, starts]);
      const bySeconds = new Map(rows.map((r) => [Number(r.seconds), Number(r.count)]));
      return seconds.map((s) => bySeconds.get(s) ?? 0);
    },
  };
}

export type AuthMailerOptions = {
  store: QuotaStore;
  send: (to: string, mail: Mail) => Promise<void>;
  secret: string;
  windows?: QuotaWindow[];
  now?: () => number;
};

/**
 * `sendLimited(to, mail)` para los correos que cualquiera puede pedir para cualquier dirección. Pasado el cupo no envía y
 * no falla: quien llama responde igual. Si el almacén del cupo falla (base de datos caída), envía: el cupo es una
 * defensa más, no debe dejar a nadie sin su enlace, y sin base de datos Better Auth tampoco llegaría hasta aquí.
 */
export function authMailer({ store, send, secret, windows = AUTH_MAIL_WINDOWS, now = Date.now }: AuthMailerOptions) {
  return async function sendLimited(to: string, mail: Mail): Promise<void> {
    const key = recipientKey(to, secret);
    const counts = await store.hit(key, windows, now()).catch((error: unknown) => {
      console.warn(
        JSON.stringify({ level: "warning", msg: "cupo de correos no disponible", error: (error as Error)?.name }),
      );
      return null;
    });
    const over = counts ? windows.findIndex((w, i) => counts[i] > w.max) : -1;
    if (over >= 0) {
      // Sin la dirección: la clave basta para ver en el registro que es siempre la misma.
      console.warn(
        JSON.stringify({
          level: "warning",
          msg: "correo de autenticación sin enviar: cupo por destinatario",
          recipient: key.slice(0, 12),
          window: windows[over].seconds,
        }),
      );
      return;
    }
    await send(to, mail);
  };
}
