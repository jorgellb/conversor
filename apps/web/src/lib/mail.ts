// Correo transaccional por SMTP (SMTP_URL), en texto plano y HTML. Sin SMTP en desarrollo, el texto (con el enlace) se
// escribe en el log del servidor.
import nodemailer, { type Transporter } from "nodemailer";

import { headerValue, type Mail } from "./mail-template";
import { SITE_NAME } from "./site";

let transport: Transporter | null = null;

/** `MAIL_FROM` con el nombre del sitio delante si solo trae la dirección: en la bandeja se lee quién lo manda. */
export function mailFrom(
  raw = process.env.MAIL_FROM || "no-responder@ejemplo.test",
): string | { name: string; address: string } {
  return raw.includes("<") ? raw : { name: headerValue(SITE_NAME, 80), address: raw.trim() };
}

export async function sendMail(to: string, mail: Mail): Promise<void> {
  const url = process.env.SMTP_URL;
  const subject = headerValue(mail.subject);
  if (!url) {
    console.info(JSON.stringify({ level: "info", msg: "correo sin SMTP (desarrollo)", to, subject, text: mail.text }));
    return;
  }
  transport ??= nodemailer.createTransport(url);
  await transport.sendMail({ from: mailFrom(), to, subject, text: mail.text, html: mail.html });
}

/**
 * Avisos que llegan después de algo ya hecho (contraseña cambiada, cuenta borrada): si el SMTP falla, lo hecho sigue
 * valiendo y la página no debe decir que ha fallado. Better Auth espera a estos ganchos, así que no se espera al SMTP.
 */
export function sendNotice(to: string, mail: Mail): void {
  sendMail(to, mail).catch((error: unknown) => {
    console.warn(
      JSON.stringify({ level: "warning", msg: "aviso por correo fallido", error: (error as Error)?.name ?? "Error" }),
    );
  });
}
