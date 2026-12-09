import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";

import Link from "@/components/Link";
import type { Locale } from "@/i18n/routing";
import { SITE_NAME, pagePath } from "@/lib/site";

import { PageHero } from "./art/MiniScene";

const TOPICS = ["file", "pay", "data", "abuse"] as const;

/**
 * Contacto (D-302): el correo como enlace y, antes de escribir, qué incluir según el motivo (o dónde se resuelve solo:
 * «Informar de un problema», Mi cuenta).
 */
export async function ContactPage({ locale, email }: { locale: Locale; email: string }) {
  const t = await getTranslations({ locale, namespace: "contact" });
  const link = (href: string) => (chunks: ReactNode) => <Link href={href}>{chunks}</Link>;
  const account = (view: string) => `${pagePath(locale, "cuenta")}#${view}`;
  const values = {
    product: SITE_NAME,
    help: link(pagePath(locale, "ayuda")),
    purchases: link(account("compras")),
    privacy: link(account("privacidad")),
    policy: link(`${pagePath(locale, "privacidad")}#derechos`),
  };
  return (
    <article>
      <PageHero kind="help" eyebrow={t("eyebrow")} title={t("title")} intro={t("intro")}>
        <a className="btn mt-6" href={`mailto:${email}`}>
          {t("write", { email })}
        </a>
        <p className="contact-note mt-4">{t.rich("helpFirst", values)}</p>
      </PageHero>
      <section className="mt-10" aria-labelledby="contact-topics">
        <h2 id="contact-topics" className="eyebrow mb-3">
          {t("topicsTitle")}
        </h2>
        <ul className="contact-grid">
          {TOPICS.map((key) => (
            <li key={key} className="card p-5">
              <h3 className="font-semibold">{t(`${key}.title`)}</h3>
              <p className="contact-note mt-2">{t.rich(`${key}.text`, values)}</p>
            </li>
          ))}
        </ul>
      </section>
      <p className="muted mt-8 text-sm">{t("safety", { product: SITE_NAME })}</p>
    </article>
  );
}
