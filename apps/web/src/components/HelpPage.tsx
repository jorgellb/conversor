import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";

import Link from "@/components/Link";
import type { Locale } from "@/i18n/routing";
import { disabledByEnv } from "@/lib/flags";
import { PLANS, TOOLS, toolBySlugEs } from "@/lib/registry";
import { SITE_NAME, pagePath, toolPath } from "@/lib/site";

import { PageHero } from "./art/MiniScene";

/** Las preguntas, por temas; cada una tiene su ancla (`/es/ayuda#password`) para enlazarla desde otras páginas. */
const TOPICS = [
  { id: "archivos", questions: ["where", "keep", "size", "formats", "use"] },
  { id: "problemas", questions: ["password", "scanned", "broken", "wrong"] },
  { id: "limites", questions: ["daily", "pass", "which"] },
  { id: "cuenta", questions: ["why", "forgot", "delete"] },
] as const;

/** Las que mandan a una herramienta: si este despliegue la tiene apagada, la pregunta no se enseña. */
const TOOL_OF: Partial<Record<string, string>> = {
  password: "desbloquear-pdf",
  scanned: "ocr-pdf",
  broken: "reparar-pdf",
};

/**
 * Centro de ayuda (D-302): las dudas de verdad (dónde va el archivo, cuánto se guarda, qué hacer si sale mal, límites,
 * pase y cuenta) con los límites reales de los planes y enlaces a la herramienta o al apartado que lo resuelve.
 */
export async function HelpPage({ locale }: { locale: Locale }) {
  const t = await getTranslations({ locale, namespace: "help" });
  const { anon, free, pro } = PLANS;
  const tool = (slug: string) => {
    const spec = toolBySlugEs(slug);
    return spec ? toolPath(locale, spec) : pagePath(locale, "convertirArchivo");
  };
  const link = (href: string) => (chunks: ReactNode) => <Link href={href}>{chunks}</Link>;
  const account = (view: string) => `${pagePath(locale, "cuenta")}#${view}`;
  const values = {
    product: SITE_NAME,
    anon: Number(anon.retention_hours),
    free: Number(free.retention_hours),
    anonMb: Number(anon.max_file_mb),
    anonFiles: Number(anon.files_per_task),
    freeMb: Number(free.max_file_mb),
    freeFiles: Number(free.files_per_task),
    passGb: Number(pro.max_file_mb) / 1024,
    passFiles: Number(pro.files_per_task),
    anonLight: Number(anon.light_tasks_day),
    freeLight: Number(free.light_tasks_day),
    n: TOOLS.filter((x) => !x.canonical_of && !disabledByEnv(x.slug_es)).length,
    privacy: link(account("privacidad")),
    files: link(account("archivos")),
    compare: link(`${pagePath(locale, "precios")}#comparar`),
    list: link(`${pagePath(locale, "precios")}#incluidas`),
    faq: link(`${pagePath(locale, "precios")}#preguntas`),
    converter: link(pagePath(locale, "convertirArchivo")),
    policy: link(`${pagePath(locale, "privacidad")}#datos`),
    contact: link(pagePath(locale, "contacto")),
    forgot: link(pagePath(locale, "recuperar")),
    unlock: link(tool("desbloquear-pdf")),
    ocr: link(tool("ocr-pdf")),
    repair: link(tool("reparar-pdf")),
  };
  const topics = TOPICS.map((topic) => ({
    id: topic.id,
    questions: topic.questions.filter((q) => !(TOOL_OF[q] && (disabledByEnv(TOOL_OF[q]) || !toolBySlugEs(TOOL_OF[q])))),
  }));
  return (
    <article>
      <PageHero kind="help" eyebrow={t("eyebrow")} title={t("title")} intro={t("intro")} />
      <div className="help-layout">
        <nav className="help-nav" aria-label={t("topicsNav")}>
          <ul>
            {topics.map((topic) => (
              <li key={topic.id}>
                <a href={`#${topic.id}`}>{t(`topics.${topic.id}`)}</a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="min-w-0">
          {topics.map((topic) => (
            <section key={topic.id} id={topic.id} className="help-topic" aria-labelledby={`${topic.id}-h`}>
              <h2 id={`${topic.id}-h`}>{t(`topics.${topic.id}`)}</h2>
              {topic.questions.map((q) => (
                <div key={q} id={q} className="help-q">
                  <h3>{t(`q.${q}.q`)}</h3>
                  <p>{t.rich(`q.${q}.a`, values)}</p>
                </div>
              ))}
            </section>
          ))}
          <aside className="help-more" aria-labelledby="help-more-h">
            <h2 id="help-more-h">{t("moreTitle")}</h2>
            <p>{t("moreText")}</p>
            <Link className="btn-secondary btn" href={pagePath(locale, "contacto")}>
              {t("moreCta")}
            </Link>
          </aside>
        </div>
      </div>
    </article>
  );
}
