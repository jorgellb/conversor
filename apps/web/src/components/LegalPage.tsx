import { getTranslations } from "next-intl/server";

import Link from "@/components/Link";
import type { Locale } from "@/i18n/routing";
import { SITE_NAME, STATIC_PAGES, pagePath, type StaticKey } from "@/lib/site";

import { PageHero } from "./art/MiniScene";
import { LEGAL, LEGAL_KEYS, parseLegal, type LegalPiece } from "./legal";

function Piece({ piece, locale }: { piece: LegalPiece; locale: Locale }) {
  if (typeof piece === "string") return piece;
  if (piece.page && piece.page in STATIC_PAGES) {
    const href = `${pagePath(locale, piece.page as StaticKey)}${piece.hash ? `#${piece.hash}` : ""}`;
    return <Link href={href}>{piece.label}</Link>;
  }
  return (
    <a href={piece.href} {...(piece.href.startsWith("https:") ? { rel: "noreferrer" } : {})}>
      {piece.label}
    </a>
  );
}

/**
 * Privacidad, términos y aviso legal (D-304): con más de dos apartados, un índice fijo a la izquierda (el de la Ayuda);
 * cada apartado con su ancla, el correo y las páginas citadas («Mi cuenta», «Precios») enlazados, y al final las otras
 * páginas legales y el contacto.
 */
export async function LegalPage({ pageKey, locale, email }: { pageKey: StaticKey; locale: Locale; email: string }) {
  const page = LEGAL[pageKey]?.[locale];
  if (!page) return <p>—</p>;
  const t = await getTranslations({ locale, namespace: "legalPage" });
  const blocks = parseLegal(page.body(SITE_NAME, `[${email}](mailto:${email})`));
  const sections = blocks.flatMap((b) => (b.kind === "h2" && b.id ? [{ id: b.id, text: b.text }] : []));
  const toc = sections.length > 2;
  const others = LEGAL_KEYS.filter((key) => key !== pageKey);
  return (
    <article>
      <PageHero kind="legal" title={page.title} intro={page.description} />
      <div className={toc ? "help-layout" : "mt-6"}>
        {toc && (
          <nav className="help-nav" aria-label={t("onThisPage")}>
            <ul>
              {sections.map((s) => (
                <li key={s.id}>
                  <a href={`#${s.id}`}>{s.text}</a>
                </li>
              ))}
            </ul>
          </nav>
        )}
        <div className="min-w-0">
          <div className="card legal-prose p-6 sm:p-10">
            {blocks.map((b, i) =>
              b.kind === "h2" ? (
                <h2 key={i} id={b.id}>
                  {b.text}
                </h2>
              ) : (
                <p key={i}>
                  {b.pieces.map((piece, j) => (
                    <Piece key={j} piece={piece} locale={locale} />
                  ))}
                </p>
              ),
            )}
          </div>
          <nav className="legal-more" aria-label={t("seeAlso")}>
            <span>{t("seeAlso")}</span>
            <ul>
              {others.map((key) => (
                <li key={key}>
                  <Link href={pagePath(locale, key)}>{LEGAL[key]?.[locale]?.title}</Link>
                </li>
              ))}
              <li>
                <Link href={pagePath(locale, "contacto")}>{t("contact")}</Link>
              </li>
            </ul>
          </nav>
        </div>
      </div>
    </article>
  );
}
