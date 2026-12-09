// Textos de los correos de la cuenta, en el idioma de la página desde la que se pidieron (D-277).
import { SITE_NAME, pagePath, webUrl } from "./site";

import type { Locale } from "@/i18n/routing";

export interface Mail {
  subject: string;
  text: string;
}

/** Better Auth lleva en el enlace la página a la que se vuelve (`callbackURL`): su idioma es el de quien pidió el correo. */
export function localeOfLink(link: string): Locale {
  try {
    const back = new URL(link).searchParams.get("callbackURL") ?? "";
    return /^\/en(\/|$)/.test(new URL(back, "http://x").pathname) ? "en" : "es";
  } catch {
    return "es";
  }
}

export function verifyMail(link: string): Mail {
  return localeOfLink(link) === "en"
    ? {
        subject: `${SITE_NAME}: confirm your email`,
        text: `Confirm your address by opening this link:\n${link}\n\nIf you did not ask for it, ignore this email.`,
      }
    : {
        subject: `${SITE_NAME}: confirma tu correo`,
        text: `Confirma tu dirección abriendo este enlace:\n${link}\n\nSi no lo has pedido tú, ignora este correo.`,
      };
}

/** Cambio de correo (D-279): llega al de siempre; al aceptarlo, se confirma el nuevo con `verifyMail`. */
export function changeEmailMail(link: string, newEmail: string): Mail {
  return localeOfLink(link) === "en"
    ? {
        subject: `${SITE_NAME}: confirm your email change`,
        text: `You asked to change your account email to ${newEmail}. To accept, open this link (it expires in one hour):\n${link}\n\nWe will then send another link to the new address.\n\nIf it was not you, do not open it: change your password and close the other sessions from your account.`,
      }
    : {
        subject: `${SITE_NAME}: confirma el cambio de correo`,
        text: `Has pedido cambiar el correo de tu cuenta a ${newEmail}. Para aceptarlo, abre este enlace (caduca en una hora):\n${link}\n\nDespués mandaremos otro enlace a la dirección nueva.\n\nSi no has sido tú, no lo abras: cambia la contraseña y cierra las demás sesiones desde tu cuenta.`,
      };
}

export function magicMail(link: string): Mail {
  return localeOfLink(link) === "en"
    ? {
        subject: `${SITE_NAME}: your sign-in link`,
        text: `Open this link to sign in (it expires in 5 minutes):\n${link}\n\nIf you did not ask for it, ignore this email.`,
      }
    : {
        subject: `${SITE_NAME}: tu enlace para entrar`,
        text: `Abre este enlace para entrar (caduca en 5 minutos):\n${link}\n\nSi no lo has pedido tú, ignora este correo.`,
      };
}

/** El token va en el fragmento de la página de la contraseña nueva, no en la consulta: no llega a ningún registro. */
export function resetMail(link: string, token: string): Mail {
  const locale = localeOfLink(link);
  const page = `${webUrl()}${pagePath(locale, "nuevaContrasena")}#${token}`;
  return locale === "en"
    ? {
        subject: `${SITE_NAME}: change your password`,
        text: `To choose a new password, open this link (it expires in one hour):\n${page}\n\nIf you did not ask for it, ignore this email.`,
      }
    : {
        subject: `${SITE_NAME}: cambiar la contraseña`,
        text: `Para elegir una contraseña nueva, abre este enlace (caduca en una hora):\n${page}\n\nSi no lo has pedido tú, ignora este correo.`,
      };
}

/**
 * Alguien intenta crear una cuenta con un correo que ya la tiene. La página responde lo mismo en los dos casos (no revela
 * qué correos tienen cuenta); sin este aviso, quien no recordaba su cuenta esperaría un correo que nunca llega.
 */
export function existingAccountMail(locale: Locale): Mail {
  const signIn = `${webUrl()}${pagePath(locale, "entrar")}`;
  const forgot = `${webUrl()}${pagePath(locale, "recuperar")}`;
  return locale === "en"
    ? {
        subject: `${SITE_NAME}: you already have an account`,
        text: `Someone tried to create an account with this email, but you already have one.\n\nSign in: ${signIn}\nForgot your password? ${forgot}\n\nIf it was not you, ignore this email: nothing has changed.`,
      }
    : {
        subject: `${SITE_NAME}: ya tienes una cuenta`,
        text: `Alguien ha intentado crear una cuenta con este correo, pero ya tienes una.\n\nEntrar: ${signIn}\n¿Has olvidado la contraseña? ${forgot}\n\nSi no has sido tú, ignora este correo: no ha cambiado nada.`,
      };
}
