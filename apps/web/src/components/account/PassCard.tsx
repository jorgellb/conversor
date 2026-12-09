"use client";

import { useTranslations } from "next-intl";
import Link from "@/components/Link";
import { useEffect, useState } from "react";

import { timeLeft } from "@/lib/account";

import { LoadError, useDates, useResource } from "./shared";

interface PassInfo {
  active: boolean;
  expires_at: string | null;
  unlimited: boolean;
}

export function PassCard() {
  const t = useTranslations("account");
  const { locale, when } = useDates();
  const pass = useResource<PassInfo>("/v1/billing/pass");
  const [, tick] = useState(0);
  // La cuenta atrás se refresca cada minuto.
  useEffect(() => {
    const id = window.setInterval(() => tick((n) => n + 1), 60_000);
    return () => window.clearInterval(id);
  }, []);
  const p = pass.data;
  return (
    <section
      id="pase"
      className="acc-card acc-pass"
      aria-labelledby="pase-t"
      data-pass-state={p?.active ? "active" : "none"}
    >
      <div className="acc-pass-text">
        <h3 id="pase-t" className="acc-h2">
          {t("passTitle")}
        </h3>
        {p?.active && p.expires_at ? (
          <>
            <p className="acc-pass-status">
              <span className="acc-dot" aria-hidden="true" />
              {t("passActive", { date: when(p.expires_at) })}
            </p>
            <p className="muted text-sm">
              {timeLeft(p.expires_at) && t("remaining", { time: timeLeft(p.expires_at) })}
            </p>
          </>
        ) : p?.unlimited ? (
          <p className="acc-pass-status">
            <span className="acc-dot" aria-hidden="true" />
            {t("passUnlimited")}
          </p>
        ) : (
          <>
            {p && <p className="muted">{t("passNone")}</p>}
            {!p && pass.failed && <LoadError onRetry={() => void pass.reload()} />}
            {!p && !pass.failed && (
              <p className="muted" role="status">
                <span aria-hidden="true">…</span>
                <span className="sr-only">{t("loading")}</span>
              </p>
            )}
          </>
        )}
      </div>
      {p && !p.unlimited && (
        <Link className="btn" href={`/${locale}/${locale === "en" ? "pass" : "pase"}`}>
          {p.active ? t("passExtend") : t("passBuy")}
        </Link>
      )}
    </section>
  );
}
