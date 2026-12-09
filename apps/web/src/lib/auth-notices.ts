// Avisos de seguridad que Better Auth no manda solo (D-335 los dejó pendientes): contraseña cambiada desde el perfil y
// cambio de correo terminado, este a la dirección antigua. Deciden a quién y qué mandar a partir de lo que ya ha pasado;
// no cambian la respuesta ni el flujo, y el correo sale sin esperar al SMTP (`sendNotice`).
import { isAPIError } from "better-auth/api";

import { emailChangedMail, localeOfReferer, passwordChangedMail, verificationPayload, type Mail } from "./auth-mails";
import { sendNotice } from "./mail";

export type Notice = { to: string; mail: Mail };

/** Lo que se usa del contexto de `hooks.after` (la petición ya respondida, con `context.returned`). */
export type AfterRequest = {
  path?: string;
  body?: unknown;
  headers?: Headers;
  request?: Request;
  context: { returned?: unknown };
};

/** Lo que se usa del contexto de la petición en `databaseHooks.user.update.after`. */
export type UpdateRequest = { path?: string; query?: unknown; headers?: Headers; request?: Request } | null;

const referer = (ctx: { headers?: Headers; request?: Request }) =>
  ctx.request?.headers.get("referer") ?? ctx.headers?.get("referer");

/**
 * `/change-password` respondió bien: aviso a la cuenta, en el idioma del perfil (Referer). Better Auth responde
 * `{ token, user }`; con la contraseña actual mal, o cualquier otro fallo, `returned` es un `APIError` y no se avisa.
 */
export function passwordChangeNotice(ctx: AfterRequest): Notice | null {
  if (ctx.path !== "/change-password") return null;
  const returned = ctx.context.returned;
  if (!returned || typeof returned !== "object" || returned instanceof Error || isAPIError(returned)) return null;
  const email = (returned as { user?: { email?: unknown } }).user?.email;
  if (typeof email !== "string" || email === "") return null;
  // Better Auth solo cierra las demás sesiones si se le pide (`revokeOtherSessions`); si no, el correo no lo dice.
  const sessionsClosed = (ctx.body as { revokeOtherSessions?: unknown } | undefined)?.revokeOtherSessions === true;
  return { to: email, mail: passwordChangedMail(localeOfReferer(referer(ctx)), { sessionsClosed }) };
}

/**
 * El cambio de correo se completa en `/verify-email` con el token `change-email-verification`: Better Auth comprueba la
 * firma y que `email` sea todavía el de la cuenta, y solo entonces guarda `updateTo`. Este gancho corre tras guardarlo,
 * así que `email` del token es la dirección antigua. Cualquier otra actualización del usuario no avisa.
 * El idioma es el de la página a la que se vuelve (`callbackURL`, el perfil desde el que se pidió).
 */
export function emailChangeNotice(user: { email?: unknown }, ctx: UpdateRequest): Notice | null {
  if (ctx?.path !== "/verify-email") return null;
  const query = (ctx.query ?? {}) as { token?: unknown; callbackURL?: unknown };
  const payload = verificationPayload(typeof query.token === "string" ? query.token : undefined);
  if (payload?.requestType !== "change-email-verification") return null;
  const { email: oldEmail, updateTo } = payload;
  const newEmail = typeof user.email === "string" ? user.email.toLowerCase() : "";
  if (typeof oldEmail !== "string" || oldEmail === "" || newEmail === "") return null;
  if (updateTo !== newEmail || oldEmail.toLowerCase() === newEmail) return null;
  const page = typeof query.callbackURL === "string" ? query.callbackURL : referer(ctx);
  return { to: oldEmail, mail: emailChangedMail(localeOfReferer(page), newEmail) };
}

/** Cualquier fallo al componer el aviso se queda en el registro: lo hecho ya vale y la respuesta no cambia. */
function safely(make: () => Notice | null, send: (to: string, mail: Mail) => void): void {
  try {
    const notice = make();
    if (notice) send(notice.to, notice.mail);
  } catch (error) {
    console.warn(
      JSON.stringify({ level: "warning", msg: "aviso por correo no compuesto", error: (error as Error)?.name }),
    );
  }
}

/** Para `hooks.after`: se llama en cada petición de Better Auth y solo actúa en `/change-password` correcto. */
export function noticeAfterRequest(ctx: AfterRequest, send: (to: string, mail: Mail) => void = sendNotice): void {
  safely(() => passwordChangeNotice(ctx), send);
}

/** Para `databaseHooks.user.update.after`: solo actúa cuando se acaba de guardar el correo nuevo. */
export function noticeAfterUserUpdate(
  user: { email?: unknown },
  ctx: UpdateRequest,
  send: (to: string, mail: Mail) => void = sendNotice,
): void {
  safely(() => emailChangeNotice(user, ctx), send);
}
