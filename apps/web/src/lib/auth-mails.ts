// Textos de los correos de la cuenta, en el idioma de la página desde la que se pidieron (D-277), en texto plano y HTML
// con la plantilla común (`mail-template.ts`). Las caducidades son las de Better Auth: verificación y cambio de correo,
// una hora (`emailVerification.expiresIn`); contraseña, una hora (`resetPasswordTokenExpiresIn`); enlace mágico, 5 min.
import { compose, type Block, type Mail } from "./mail-template";
import { SITE_NAME, pagePath, webUrl } from "./site";

import type { Locale } from "@/i18n/routing";

export type { Mail };

/** Better Auth lleva en el enlace la página a la que se vuelve (`callbackURL`): su idioma es el de quien pidió el correo. */
export function localeOfLink(link: string): Locale {
  try {
    const back = new URL(link).searchParams.get("callbackURL") ?? "";
    return /^\/en(\/|$)/.test(new URL(back, "http://x").pathname) ? "en" : "es";
  } catch {
    return "es";
  }
}

/** Idioma de la página desde la que se hizo la petición (cabecera Referer), para los correos sin enlace de vuelta. */
export function localeOfReferer(referer: string | null | undefined): Locale {
  try {
    return /^\/en(\/|$)/.test(new URL(referer ?? "", "http://x").pathname) ? "en" : "es";
  } catch {
    return "es";
  }
}

/** Lo que lleva el token de verificación de Better Auth (un JWT), sin comprobar la firma: solo sirve para elegir el texto. */
export type VerificationPayload = { email?: unknown; updateTo?: unknown; requestType?: unknown };

export function verificationPayload(token: string | undefined): VerificationPayload | null {
  try {
    const payload = JSON.parse(Buffer.from((token ?? "").split(".")[1] ?? "", "base64url").toString("utf8"));
    return payload && typeof payload === "object" ? (payload as VerificationPayload) : null;
  } catch {
    return null;
  }
}

/** Si el token lleva `updateTo`, confirma la dirección nueva de un cambio de correo. */
function isNewAddress(token: string | undefined): boolean {
  const updateTo = verificationPayload(token)?.updateTo;
  return typeof updateTo === "string" && updateTo !== "";
}

/**
 * La dirección con solo la primera letra del nombre y el dominio («j•••@ejemplo.com»): quien la ve reconoce si es la
 * suya, y quien ha perdido la cuenta no le da a nadie la dirección entera de quien se la ha quedado.
 */
export function maskEmail(email: string): string {
  const at = email.lastIndexOf("@");
  if (at < 1) return "•••";
  return `${Array.from(email)[0]}•••${email.slice(at)}`;
}

const mail = (locale: Locale, subject: string, blocks: Block[], notes: Block[] = []) =>
  compose(locale, SITE_NAME, webUrl(), subject, blocks, notes);

const IGNORE: Record<Locale, Block> = {
  es: { kind: "note", text: "Si no lo has pedido tú, ignora este correo: no cambiará nada." },
  en: { kind: "note", text: "If you did not ask for this, ignore this email: nothing will change." },
};

export function verifyMail(link: string, token?: string): Mail {
  const locale = localeOfLink(link);
  const changing = isNewAddress(token);
  return locale === "en"
    ? mail(
        "en",
        changing ? `${SITE_NAME}: confirm your new email` : `${SITE_NAME}: confirm your email`,
        [
          {
            kind: "p",
            text: changing
              ? `To finish changing the email of your ${SITE_NAME} account to this address, confirm it.`
              : `Thank you for signing up for ${SITE_NAME}. To start using your account, confirm this is your address.`,
          },
          { kind: "button", label: "Confirm my email", url: link },
          { kind: "p", text: "The link expires in one hour." },
        ],
        [IGNORE.en],
      )
    : mail(
        "es",
        changing ? `${SITE_NAME}: confirma tu correo nuevo` : `${SITE_NAME}: confirma tu correo`,
        [
          {
            kind: "p",
            text: changing
              ? `Para terminar de cambiar el correo de tu cuenta de ${SITE_NAME} a esta dirección, confírmala.`
              : `Gracias por crear tu cuenta en ${SITE_NAME}. Para empezar a usarla, confirma que esta dirección es tuya.`,
          },
          { kind: "button", label: "Confirmar mi correo", url: link },
          { kind: "p", text: "El enlace caduca en una hora." },
        ],
        [IGNORE.es],
      );
}

/** Cambio de correo (D-279): llega al de siempre; al aceptarlo, se confirma el nuevo con `verifyMail`. */
export function changeEmailMail(link: string, newEmail: string): Mail {
  return localeOfLink(link) === "en"
    ? mail(
        "en",
        `${SITE_NAME}: confirm your email change`,
        [
          { kind: "p", text: `You asked to change your account email to ${newEmail}.` },
          { kind: "button", label: "Accept the change", url: link },
          {
            kind: "p",
            text: "The link expires in one hour. We will then send another link to the new address, and the change is made when you open it.",
          },
        ],
        [
          {
            kind: "note",
            text: "If it was not you, do not open the link: change your password and close the other sessions from your account.",
          },
        ],
      )
    : mail(
        "es",
        `${SITE_NAME}: confirma el cambio de correo`,
        [
          { kind: "p", text: `Has pedido cambiar el correo de tu cuenta a ${newEmail}.` },
          { kind: "button", label: "Aceptar el cambio", url: link },
          {
            kind: "p",
            text: "El enlace caduca en una hora. Después mandaremos otro enlace a la dirección nueva, y el cambio se hace al abrirlo.",
          },
        ],
        [
          {
            kind: "note",
            text: "Si no has sido tú, no abras el enlace: cambia la contraseña y cierra las demás sesiones desde tu cuenta.",
          },
        ],
      );
}

export function magicMail(link: string): Mail {
  return localeOfLink(link) === "en"
    ? mail(
        "en",
        `${SITE_NAME}: your sign-in link`,
        [
          { kind: "p", text: `Use this link to sign in to ${SITE_NAME} without a password.` },
          { kind: "button", label: `Sign in to ${SITE_NAME}`, url: link },
          { kind: "p", text: "It expires in 5 minutes and only works once." },
        ],
        [IGNORE.en],
      )
    : mail(
        "es",
        `${SITE_NAME}: tu enlace para entrar`,
        [
          { kind: "p", text: `Usa este enlace para entrar en ${SITE_NAME} sin contraseña.` },
          { kind: "button", label: `Entrar en ${SITE_NAME}`, url: link },
          { kind: "p", text: "Caduca en 5 minutos y solo vale una vez." },
        ],
        [IGNORE.es],
      );
}

/** El token va en el fragmento de la página de la contraseña nueva, no en la consulta: no llega a ningún registro. */
export function resetMail(link: string, token: string): Mail {
  const locale = localeOfLink(link);
  const page = `${webUrl()}${pagePath(locale, "nuevaContrasena")}#${token}`;
  return locale === "en"
    ? mail(
        "en",
        `${SITE_NAME}: change your password`,
        [
          { kind: "p", text: `You asked to choose a new password for your ${SITE_NAME} account.` },
          { kind: "button", label: "Choose a new password", url: page },
          { kind: "p", text: "The link expires in one hour. Changing it signs out your other sessions." },
        ],
        [{ kind: "note", text: "If you did not ask for this, ignore this email: your password stays the same." }],
      )
    : mail(
        "es",
        `${SITE_NAME}: cambiar la contraseña`,
        [
          { kind: "p", text: `Has pedido elegir una contraseña nueva para tu cuenta de ${SITE_NAME}.` },
          { kind: "button", label: "Elegir una contraseña nueva", url: page },
          { kind: "p", text: "El enlace caduca en una hora. Al cambiarla se cierran tus otras sesiones." },
        ],
        [{ kind: "note", text: "Si no lo has pedido tú, ignora este correo: tu contraseña no cambia." }],
      );
}

/**
 * Aviso después de cambiar la contraseña, con el enlace de recuperarla o desde el perfil: si no ha sido la persona, que lo
 * sepa y sepa qué hacer. Lo de las sesiones se dice solo si es verdad: al recuperarla se cierran siempre
 * (`revokeSessionsOnPasswordReset`); desde el perfil, solo si se marcó cerrar las demás. Elegir otra contraseña con el
 * enlace las cierra todas, así que es el remedio en los dos casos.
 */
export function passwordChangedMail(
  locale: Locale,
  { sessionsClosed = true }: { sessionsClosed?: boolean } = {},
): Mail {
  const forgot = `${webUrl()}${pagePath(locale, "recuperar")}`;
  const contact = `${webUrl()}${pagePath(locale, "contacto")}`;
  return locale === "en"
    ? mail("en", `${SITE_NAME}: your password has been changed`, [
        {
          kind: "p",
          text: sessionsClosed
            ? `The password of your ${SITE_NAME} account has just been changed and your other sessions have been closed.`
            : `The password of your ${SITE_NAME} account has just been changed. Your other sessions are still open.`,
        },
        { kind: "p", text: "If it was you, there is nothing else to do." },
        {
          kind: "p",
          text: sessionsClosed
            ? "If it was not you, choose a new password right away and write to us."
            : "If it was not you, choose a new password right away (that closes every session) and write to us.",
        },
        { kind: "button", label: "Choose a new password", url: forgot },
        { kind: "link", label: "Contact", url: contact },
      ])
    : mail("es", `${SITE_NAME}: se ha cambiado tu contraseña`, [
        {
          kind: "p",
          text: sessionsClosed
            ? `Se acaba de cambiar la contraseña de tu cuenta de ${SITE_NAME} y se han cerrado tus otras sesiones.`
            : `Se acaba de cambiar la contraseña de tu cuenta de ${SITE_NAME}. Tus otras sesiones siguen abiertas.`,
        },
        { kind: "p", text: "Si has sido tú, no tienes que hacer nada más." },
        {
          kind: "p",
          text: sessionsClosed
            ? "Si no has sido tú, elige otra contraseña ahora mismo y escríbenos."
            : "Si no has sido tú, elige otra contraseña ahora mismo (así se cierran todas las sesiones) y escríbenos.",
        },
        { kind: "button", label: "Elegir una contraseña nueva", url: forgot },
        { kind: "link", label: "Contacto", url: contact },
      ]);
}

/**
 * Aviso a la dirección antigua cuando se confirma la nueva (D-279): la nueva va enmascarada. Desde ahora los enlaces para
 * entrar y para recuperar la contraseña van a la nueva, así que quien no lo ha hecho solo puede escribirnos.
 */
export function emailChangedMail(locale: Locale, newEmail: string): Mail {
  const contact = `${webUrl()}${pagePath(locale, "contacto")}`;
  const masked = maskEmail(newEmail);
  return locale === "en"
    ? mail("en", `${SITE_NAME}: your account email has been changed`, [
        {
          kind: "p",
          text: `The email of your ${SITE_NAME} account is now ${masked}. This address no longer has access.`,
        },
        { kind: "p", text: "If it was you, there is nothing else to do." },
        {
          kind: "p",
          text: "If it was not you, write to us right away from this address so we can help you get your account back.",
        },
        { kind: "button", label: "Contact us", url: contact },
      ])
    : mail("es", `${SITE_NAME}: se ha cambiado el correo de tu cuenta`, [
        {
          kind: "p",
          text: `El correo de tu cuenta de ${SITE_NAME} es ahora ${masked}. Con esta dirección ya no se puede entrar.`,
        },
        { kind: "p", text: "Si has sido tú, no tienes que hacer nada más." },
        {
          kind: "p",
          text: "Si no has sido tú, escríbenos cuanto antes desde esta dirección para que te ayudemos a recuperar la cuenta.",
        },
        { kind: "button", label: "Escribirnos", url: contact },
      ]);
}

/** Confirmación de que la cuenta se ha borrado (la página ya lo dice; el correo queda como constancia). */
export function accountDeletedMail(locale: Locale): Mail {
  const contact = `${webUrl()}${pagePath(locale, "contacto")}`;
  return locale === "en"
    ? mail(
        "en",
        `${SITE_NAME}: your account has been deleted`,
        [
          {
            kind: "p",
            text: `Your ${SITE_NAME} account and the data linked to it have been deleted, except invoices, which are kept for as long as the law requires.`,
          },
          { kind: "p", text: "You can create a new account whenever you want with this same email." },
        ],
        [
          {
            kind: "note",
            text: `If it was not you, write to us at ${contact}`,
            links: [contact],
          },
        ],
      )
    : mail(
        "es",
        `${SITE_NAME}: se ha borrado tu cuenta`,
        [
          {
            kind: "p",
            text: `Se ha borrado tu cuenta de ${SITE_NAME} y los datos asociados a ella, salvo las facturas, que se conservan el tiempo que exige la ley.`,
          },
          { kind: "p", text: "Puedes crear otra cuenta cuando quieras con este mismo correo." },
        ],
        [
          {
            kind: "note",
            text: `Si no has sido tú, escríbenos en ${contact}`,
            links: [contact],
          },
        ],
      );
}

/**
 * Alguien intenta crear una cuenta con un correo que ya la tiene. La página responde lo mismo en los dos casos (no revela
 * qué correos tienen cuenta); sin este aviso, quien no recordaba su cuenta esperaría un correo que nunca llega.
 */
export function existingAccountMail(locale: Locale): Mail {
  const signIn = `${webUrl()}${pagePath(locale, "entrar")}`;
  const forgot = `${webUrl()}${pagePath(locale, "recuperar")}`;
  return locale === "en"
    ? mail(
        "en",
        `${SITE_NAME}: you already have an account`,
        [
          { kind: "p", text: "Someone tried to create an account with this email, but you already have one." },
          { kind: "button", label: `Sign in to ${SITE_NAME}`, url: signIn },
          { kind: "link", label: "Forgot your password?", url: forgot },
        ],
        [{ kind: "note", text: "If it was not you, ignore this email: nothing has changed." }],
      )
    : mail(
        "es",
        `${SITE_NAME}: ya tienes una cuenta`,
        [
          { kind: "p", text: "Alguien ha intentado crear una cuenta con este correo, pero ya tienes una." },
          { kind: "button", label: `Entrar en ${SITE_NAME}`, url: signIn },
          { kind: "link", label: "¿Has olvidado la contraseña?", url: forgot },
        ],
        [{ kind: "note", text: "Si no has sido tú, ignora este correo: no ha cambiado nada." }],
      );
}
