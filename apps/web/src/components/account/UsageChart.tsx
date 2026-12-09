"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";

import { niceMax, type UsageDay } from "@/lib/account";

import { useDates } from "./shared";

const SERIES = ["light", "heavy", "ai"] as const;

/** Actividad de los últimos 30 días, en columnas apiladas (D-279). La tabla con los mismos datos va debajo. */
export function UsageChart({ days }: { days: UsageDay[] }) {
  const t = useTranslations("account");
  const { lang } = useDates();
  const [active, setActive] = useState<number | null>(null);
  const label = (iso: string) =>
    new Date(`${iso}T12:00:00`).toLocaleDateString(lang, { day: "numeric", month: "short" });
  const totals = days.map((d) => d.light + d.heavy + d.ai);
  const total = totals.reduce((a, b) => a + b, 0);
  if (!total) return <p className="muted">{t("activityEmpty")}</p>;
  const max = niceMax(Math.max(...totals));
  const used = SERIES.filter((s) => days.some((d) => d[s] > 0));
  const shown = active === null ? null : days[active];
  return (
    <div className="acc-chart">
      <ul className="acc-legend">
        {used.map((s) => (
          <li key={s}>
            <span className="acc-swatch" data-series={s} aria-hidden="true" />
            {t(`usageKind.${s}`)}
          </li>
        ))}
      </ul>
      <div
        className="acc-plot"
        role="img"
        aria-label={t("activityLabel", { total, days: days.length })}
        onMouseLeave={() => setActive(null)}
      >
        <span className="acc-axis" style={{ bottom: "100%" }} aria-hidden="true">
          {max}
        </span>
        <span className="acc-axis" style={{ bottom: "50%" }} aria-hidden="true">
          {max / 2}
        </span>
        <div className="acc-bars">
          {days.map((d, i) => (
            <div
              key={d.date}
              className="acc-slot"
              data-active={active === i || undefined}
              onMouseEnter={() => setActive(i)}
              onClick={() => setActive(i)}
            >
              <div className="acc-stack" style={{ height: `${(totals[i] / max) * 100}%` }}>
                {[...SERIES]
                  .reverse()
                  .filter((s) => d[s] > 0)
                  .map((s) => (
                    <span key={s} data-series={s} style={{ flexGrow: d[s] }} />
                  ))}
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="acc-chart-foot">
        <span>{label(days[0].date)}</span>
        <span className="acc-tip" aria-hidden="true">
          {shown
            ? `${label(shown.date)}: ${used.map((s) => `${shown[s]} ${t(`usageShort.${s}`)}`).join(" · ")}`
            : t("activityTotal", { total })}
        </span>
        <span>{label(days[days.length - 1].date)}</span>
      </div>
      <details className="acc-details">
        <summary>{t("activityTable")}</summary>
        <div className="acc-table-wrap">
          <table className="acc-table">
            <thead>
              <tr>
                <th scope="col">{t("date")}</th>
                {used.map((s) => (
                  <th key={s} scope="col" className="num">
                    {t(`usageKind.${s}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {days
                .map((d, i) => ({ d, i }))
                .filter(({ i }) => totals[i] > 0)
                .reverse()
                .map(({ d }) => (
                  <tr key={d.date}>
                    <td>{label(d.date)}</td>
                    {used.map((s) => (
                      <td key={s} className="num">
                        {d[s]}
                      </td>
                    ))}
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
