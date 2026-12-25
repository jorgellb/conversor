import type { Metadata } from "next";
import { getLocale, getTranslations } from "next-intl/server";
import { headers } from "next/headers";

import { CategoryIcon, categoryColor } from "@/components/art/CategoryIcon";
import Link from "@/components/Link";
import { PageLink } from "@/components/PageLink";
import type { Locale } from "@/i18n/routing";
import { disabledByEnv } from "@/lib/flags";
import { notFoundMetadata } from "@/lib/page-text";
import { CATEGORIES, nameOf, slugOf, summaryOf, TOOLS } from "@/lib/registry";
import { suggestFromPath } from "@/lib/search";
import { saidOf } from "@/lib/search-words";
import { CATEGORY_PAGES, categoryPath, toolPath } from "@/lib/site";

// El título de una página que no existe (D-279): sin esto salía el de la portada. Lo da también la ruta que llama a
// notFound(), para que no cambie al hidratar.
export async function generateMetadata(): Promise<Metadata> {
  return notFoundMetadata((await getLocale()) as Locale);
}

/** Las que más se usan, cuando la dirección no se parece a ninguna (las mismas que abren la portada). */
const POPULAR = ["comprimir-pdf", "unir-pdf", "pdf-a-word", "jpg-a-pdf"];

/**
 * Página que no existe (D-301): propone las herramientas que se parecen a la dirección escrita (las palabras de la ruta,
 * con erratas corregidas y también en el otro idioma) o, si ninguna se parece, las más usadas; y los apartados.
 */
export default async function LocaleNotFound() {
  const locale = (await getLocale()) as Locale;
  const t = await getTranslations("notFound");
  const other: Locale = locale === "es" ? "en" : "es";
  const tools = TOOLS.filter((tool) => !tool.canonical_of && !disabledByEnv(tool.slug_es)).map((tool) => ({
    tool,
    slug: slugOf(tool, locale),
    name: nameOf(tool, locale),
    summary: summaryOf(tool, locale),
    extra: `${nameOf(tool, other)} ${slugOf(tool, other)}`,
    said: saidOf(tool.slug_es, locale),
  }));
  const path = (await headers()).get("x-pathname") ?? "";
  const similar = suggestFromPath(path, tools, 6);
  const shown = similar.length
    ? similar
    : POPULAR.map((slug) => tools.find((x) => x.tool.slug_es === slug)).filter((x) => x !== undefined);
  const categories = CATEGORIES.filter(
    (cat) => CATEGORY_PAGES[cat.id] && tools.some((x) => x.tool.category === cat.id),
  );
  return (
    <div className="mx-auto max-w-3xl px-4 py-14 sm:py-16">
      <div className="text-center">
        <p className="eyebrow">404</p>
        <h1 className="mt-2 text-4xl font-extrabold">{t("title")}</h1>
        <p className="muted mt-3">{t("text")}</p>
      </div>
      {shown.length > 0 && (
        <section className="mt-10" aria-labelledby="nf-tools" data-not-found={similar.length ? "similar" : "popular"}>
          <h2 id="nf-tools" className="eyebrow mb-3">
            {t(similar.length ? "similar" : "popular")}
          </h2>
          <ul className="grid gap-3 sm:grid-cols-2">
            {shown.map(({ tool, name, summary }) => (
              <li key={tool.slug_es} className="tool-card p-4" style={categoryColor(tool.category)}>
                <span className="icon-tile" style={categoryColor(tool.category)}>
                  <CategoryIcon id={tool.category} size={18} />
                </span>
                <PageLink
                  href={toolPath(locale, tool)}
                  className="flex-1 after:absolute after:inset-0 after:content-['']"
                >
                  <span className="display block font-semibold">{name}</span>
                  <span className="muted mt-1 block text-sm">{summary}</span>
                </PageLink>
              </li>
            ))}
          </ul>
        </section>
      )}
      <nav className="mt-10" aria-labelledby="nf-sections">
        <h2 id="nf-sections" className="eyebrow mb-3">
          {t("sections")}
        </h2>
        <ul className="flex flex-wrap gap-2">
          {categories.map((cat) => (
            <li key={cat.id}>
              <PageLink href={categoryPath(locale, cat.id)} className="chip no-underline">
                {locale === "en" ? cat.en : cat.es}
              </PageLink>
            </li>
          ))}
        </ul>
      </nav>
      <div className="mt-10 text-center">
        <Link className="btn-secondary btn" href="/">
          {t("back")}
        </Link>
      </div>
    </div>
  );
}
