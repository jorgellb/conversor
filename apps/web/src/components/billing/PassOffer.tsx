"use client";

import { useLocale, useTranslations } from "next-intl";
import Link from "@/components/Link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { formatEuros, passState, type PassState } from "@/lib/billing";

/**
 * Lo que ve quien intenta usar una herramienta avanzada sin pase (`tool`): qué es, qué cuesta y el camino para tenerlo. Con
 * `limit` (D-300) es lo que ve quien llega a un límite de su plan (tareas del día, tamaño, archivos, páginas): el pase los
 * amplía. Quien ya tiene el pase no lo ve, porque comprarlo otra vez no le daría nada.
 */
export function PassOffer({ compact = false, reason = "tool" }: { compact?: boolean; reason?: "tool" | "limit" }) {
  const t = useTranslations("passOffer");
  const locale = useLocale();
  const pathname = usePathname();
  const [state, setState] = useState<PassState | null>(null);
  useEffect(() => {
    passState()
      .then(setState)
      .catch(() => setState({ signedIn: false, active: false, expiresAt: null }));
  }, []);
  if (reason === "limit" && (!state || state.active)) return null;
  const back = encodeURIComponent(pathname);
  const passHref = `/${locale}/${locale === "en" ? "pass" : "pase"}?volver=${back}`;
  const signUp = `/${locale}/${locale === "en" ? "sign-up" : "registro"}?volver=${encodeURIComponent(passHref)}`;
  const signIn = `/${locale}/${locale === "en" ? "sign-in" : "entrar"}?volver=${encodeURIComponent(passHref)}`;
  const title = reason === "limit" ? t("limitTitle") : t("offerTitle");
  return (
    <section
      className={`pass-offer ${compact ? "pass-offer-compact" : ""}`}
      aria-label={title}
      data-pass-offer={reason}
    >
      <div className="pass-offer-price" aria-hidden="true">
        {/* «1 €» en español y «€1» en inglés, como en sus textos («Get the pass for €1»). */}
        <span className="pass-offer-amount">{formatEuros(100, locale)}</span>
        <span className="pass-offer-unit">{t("perDay")}</span>
      </div>
      <div className="pass-offer-body">
        <h2 className="pass-offer-title">{title}</h2>
        <p className="muted text-sm">
          {reason === "limit" ? t("limitText") : t("offerText")}
          {reason === "limit" && state?.signedIn === false && ` ${t("limitAccount")}`}
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {state?.signedIn === false ? (
            <>
              <Link className="btn" href={signUp}>
                {t("signUpToBuy")}
              </Link>
              <Link className="btn-secondary btn" href={signIn}>
                {t("signIn")}
              </Link>
            </>
          ) : (
            <Link className="btn" href={passHref}>
              {t("buy")}
            </Link>
          )}
          <span className="muted text-xs">{t("noRenewal")}</span>
        </div>
      </div>
    </section>
  );
}
