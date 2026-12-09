// Better Auth (2): correo y contraseña, enlace mágico, Google opcional, administración y JWT para la API.
import { betterAuth } from "better-auth";
import { createAuthMiddleware } from "better-auth/api";
import { nextCookies } from "better-auth/next-js";
import { admin, jwt, magicLink } from "better-auth/plugins";
import { Pool } from "pg";

import {
  accountDeletedMail,
  changeEmailMail,
  existingAccountMail,
  localeOfReferer,
  magicMail,
  passwordChangedMail,
  resetMail,
  verifyMail,
} from "./auth-mails";
import { authMailer, pgQuotaStore } from "./auth-mail-quota";
import { noticeAfterRequest, noticeAfterUserUpdate } from "./auth-notices";
import { sendMail, sendNotice } from "./mail";
import { SITE_NAME } from "./site";

function build() {
  const baseURL = (process.env.BETTER_AUTH_URL || "http://localhost:3000").replace(/\/$/, "");
  const google =
    process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET
      ? { google: { clientId: process.env.GOOGLE_CLIENT_ID, clientSecret: process.env.GOOGLE_CLIENT_SECRET } }
      : {};
  const database = new Pool({ connectionString: process.env.AUTH_DATABASE_URL, max: 5 });
  // Correos que cualquiera puede pedir para cualquier dirección: con cupo por destinatario (`auth-mail-quota.ts`).
  // Los avisos de lo ya hecho (`sendNotice`) van sin él.
  const sendLimited = authMailer({
    store: pgQuotaStore(database),
    send: sendMail,
    secret: process.env.AUTH_SECRET ?? "",
  });
  return betterAuth({
    appName: SITE_NAME,
    baseURL,
    secret: process.env.AUTH_SECRET,
    trustedOrigins: [baseURL],
    database,
    emailAndPassword: {
      enabled: true,
      requireEmailVerification: true,
      minPasswordLength: 10,
      // Cambiar la contraseña cierra las sesiones abiertas: es lo que se espera si alguien más la sabía.
      revokeSessionsOnPasswordReset: true,
      sendResetPassword: async ({ user, url, token }) => {
        await sendLimited(user.email, resetMail(url, token));
      },
      // Aviso de que la contraseña ha cambiado, en el idioma de la página de la contraseña nueva.
      onPasswordReset: async ({ user }, request) => {
        sendNotice(user.email, passwordChangedMail(localeOfReferer(request?.headers.get("referer"))));
      },
      onExistingUserSignUp: async ({ user }, request) => {
        await sendLimited(user.email, existingAccountMail(localeOfReferer(request?.headers.get("referer"))));
      },
    },
    emailVerification: {
      sendOnSignUp: true,
      autoSignInAfterVerification: true,
      // Con la contraseña correcta y el correo sin confirmar, otro enlace (el primero caduca en una hora).
      sendOnSignIn: true,
      sendVerificationEmail: async ({ user, url, token }) => {
        await sendLimited(user.email, verifyMail(url, token));
      },
    },
    socialProviders: google,
    user: {
      deleteUser: {
        enabled: true,
        // Constancia por correo, en el idioma de la cuenta desde la que se borró.
        afterDelete: async (user, request) => {
          sendNotice(user.email, accountDeletedMail(localeOfReferer(request?.headers.get("referer"))));
        },
      },
      // Primero se confirma desde el correo de siempre y después desde el nuevo: con la sesión sola no se cambia (D-279).
      // Al confirmar el nuevo, aviso a la dirección antigua (`databaseHooks` más abajo).
      changeEmail: {
        enabled: true,
        sendChangeEmailConfirmation: async ({ user, newEmail, url }) => {
          await sendLimited(user.email, changeEmailMail(url, newEmail));
        },
      },
    },
    // Avisos de seguridad sin gancho propio en Better Auth (`auth-notices.ts`): no tocan la respuesta ni esperan al SMTP.
    // Contraseña cambiada desde el perfil: tras `/change-password` con respuesta correcta.
    hooks: {
      after: createAuthMiddleware(async (ctx) => {
        noticeAfterRequest(ctx);
      }),
    },
    // Fin de un cambio de correo: justo después de guardar la dirección nueva en `/verify-email`.
    databaseHooks: {
      user: {
        update: {
          after: async (user, ctx) => {
            noticeAfterUserUpdate(user, ctx);
          },
        },
      },
    },
    // 30 por minuto e IP en cada ruta; las de entrar, registrarse y los correos tienen además las reglas más estrictas de
    // Better Auth (3 cada 10 s o cada minuto). La sesión y el JWT se piden en cada página: con 30 por minuto, quien navega
    // deprisa, o varias personas tras la misma IP (oficina, CGNAT del móvil), parecía no haber entrado (D-267).
    rateLimit: {
      enabled: true,
      window: 60,
      max: 30,
      customRules: { "/get-session": { window: 60, max: 600 }, "/token": { window: 60, max: 300 } },
    },
    advanced: {
      ipAddress: { ipAddressHeaders: ["cf-connecting-ip", "x-forwarded-for"] },
      // Los correos salen sin que la respuesta los espere: el tiempo del SMTP no revela si el correo tiene cuenta (D-277).
      backgroundTasks: {
        handler: (task) => {
          void task;
        },
      },
    },
    plugins: [
      jwt({
        jwks: { keyPairConfig: { alg: "EdDSA", crv: "Ed25519" } },
        jwt: {
          issuer: baseURL,
          audience: baseURL,
          expirationTime: "15m",
          definePayload: ({ user }) => ({
            email: user.email,
            email_verified: user.emailVerified,
            role: (user as { role?: string }).role ?? "user",
          }),
        },
      }),
      admin(),
      magicLink({
        sendMagicLink: async ({ email, url }) => {
          await sendLimited(email, magicMail(url));
        },
      }),
      nextCookies(),
    ],
  });
}

let instance: ReturnType<typeof build> | null = null;

/** Se crea al primer uso: así `next build` no necesita base de datos ni secretos. */
export function getAuth() {
  instance ??= build();
  return instance;
}
