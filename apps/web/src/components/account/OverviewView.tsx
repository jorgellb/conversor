"use client";

import { useTranslations } from "next-intl";
import Link from "@/components/Link";
import { useEffect, useState } from "react";

import { formatBytes, timeLeft, type Overview, type ToolMap, type Usage, type UsageDay } from "@/lib/account";
import { favorites, recent } from "@/lib/prefs";

import { PassCard } from "./PassCard";
import { Card, Empty, JobItem, Loaded, useDates, useResource } from "./shared";
import { UsageChart } from "./UsageChart";

const KINDS = ["light", "heavy", "ai"] as const;

function Meters({ usage }: { usage: Usage }) {
  const t = useTranslations("account");
  const { hour } = useDates();
  return (
    <ul className="acc-meters">
      {KINDS.filter((k) => usage[k] && usage[k].limit > 0).map((k) => {
        const { used, limit, reset_at } = usage[k];
        const level = used >= limit ? "full" : used >= limit * 0.8 ? "high" : "ok";
        return (
          <li key={k} data-level={level}>
            <p className="acc-meter-head">
              <span>{t(`usageKind.${k}`)}</span>
              <span>
                <strong>{used}</strong> / {limit}
              </span>
            </p>
            <div
              className="acc-meter"
              role="meter"
              aria-label={t(`usageKind.${k}`)}
              aria-valuemin={0}
              aria-valuemax={limit}
              aria-valuenow={Math.min(used, limit)}
            >
              <span style={{ width: `${Math.min(100, (used / limit) * 100)}%` }} />
            </div>
            <p className="acc-meter-foot">
              {level === "full" ? t("usageFull") : t("usageLeft", { n: limit - used })}
              {reset_at && <> · {t("usageReset", { time: hour(reset_at) })}</>}
            </p>
          </li>
        );
      })}
    </ul>
  );
}

function MyTools({ tools }: { tools: ToolMap }) {
  const t = useTranslations("account");
  const { locale } = useDates();
  const [lists, setLists] = useState<{ fav: string[]; rec: string[] }>({ fav: [], rec: [] });
  useEffect(() => {
    const sync = () => setLists({ fav: favorites(), rec: recent() });
    sync();
    window.addEventListener("conversor:prefs", sync);
    return () => window.removeEventListener("conversor:prefs", sync);
  }, []);
  const fav = lists.fav.filter((s) => tools[s]).slice(0, 12);
  const rec = lists.rec.filter((s) => tools[s] && !fav.includes(s)).slice(0, 8);
  const chips = (slugs: string[]) => (
    <ul className="acc-chips">
      {slugs.map((s) => (
        <li key={s}>
          <Link href={tools[s].href}>{tools[s].name}</Link>
        </li>
      ))}
    </ul>
  );
  return (
    <Card id="mis-herramientas" title={t("myTools")}>
      {!fav.length && !rec.length ? (
        <Empty
          action={
            <Link className="acc-link" href={`/${locale}`}>
              {t("seeTools")}
            </Link>
          }
        >
          {t("myToolsEmpty")}
        </Empty>
      ) : (
        <>
          {fav.length > 0 && (
            <>
              <h4 className="acc-h4">{t("favorites")}</h4>
              {chips(fav)}
            </>
          )}
          {rec.length > 0 && (
            <>
              <h4 className="acc-h4">{t("recentTools")}</h4>
              {chips(rec)}
            </>
          )}
        </>
      )}
    </Card>
  );
}

export function OverviewView({ tools }: { tools: ToolMap }) {
  const t = useTranslations("account");
  const { locale } = useDates();
  const data = useResource<Overview>("/v1/me/overview");
  const history = useResource<{ days: UsageDay[] }>("/v1/me/usage/history?days=30");
  const running = data.data?.running ?? 0;
  const { reload } = data;
  // Con algo en marcha, los números se ponen al día solos.
  useEffect(() => {
    if (!running) return;
    const id = window.setInterval(() => {
      if (!document.hidden) void reload();
    }, 6000);
    return () => window.clearInterval(id);
  }, [running, reload]);
  const sign = tools["solicitar-firmas"];
  return (
    <>
      <PassCard />
      <Loaded from={data}>
        {(o) => (
          <>
            <dl className="acc-stats">
              <div>
                <dt>{t("statFiles")}</dt>
                <dd>
                  <a href="#archivos">{o.files.count}</a>
                </dd>
                <dd className="acc-stat-note">
                  {o.files.count
                    ? `${formatBytes(o.files.bytes, locale)}${o.files.next_expiry ? ` · ${t("nextExpiry", { time: timeLeft(o.files.next_expiry) })}` : ""}`
                    : t("statFilesEmpty")}
                </dd>
              </div>
              <div>
                <dt>{t("statRunning")}</dt>
                <dd>{o.running ? <a href="#archivos">{o.running}</a> : 0}</dd>
                <dd className="acc-stat-note">{o.running ? t("statRunningNote") : t("statRunningEmpty")}</dd>
              </div>
              <div>
                <dt>{t("statShares")}</dt>
                <dd>
                  <a href="#compartidos">{o.shares.active}</a>
                </dd>
                <dd className="acc-stat-note">{t("statDownloads", { n: o.shares.downloads })}</dd>
              </div>
              {sign && (
                <div>
                  <dt>{t("statSign")}</dt>
                  <dd>
                    <a href="#compartidos">{o.signatures.open}</a>
                  </dd>
                  <dd className="acc-stat-note">{t("statSignDone", { n: o.signatures.completed })}</dd>
                </div>
              )}
            </dl>
            <Card id="uso" title={t("usage")}>
              <Meters usage={o.usage} />
              <p className="muted mt-4 text-sm">{o.plan === "pro" ? t("planPass") : t("planFree")}</p>
            </Card>
            <Card
              id="recientes"
              title={t("recentFiles")}
              aside={
                o.files.tasks > 0 && (
                  <a className="acc-link" href="#archivos">
                    {t("seeAll")}
                  </a>
                )
              }
            >
              {o.recent.length ? (
                <ul className="acc-jobs">
                  {o.recent.map((j) => (
                    <JobItem key={j.id} job={j} tools={tools} onGone={() => void data.reload()} />
                  ))}
                </ul>
              ) : (
                <Empty
                  action={
                    <Link className="acc-link" href={`/${locale}`}>
                      {t("seeTools")}
                    </Link>
                  }
                >
                  {t("recentEmpty", { hours: o.retention.hours })}
                </Empty>
              )}
            </Card>
          </>
        )}
      </Loaded>
      <MyTools tools={tools} />
      <Card id="actividad" title={t("activity")}>
        <Loaded from={history}>{(h) => <UsageChart days={h.days} />}</Loaded>
      </Card>
    </>
  );
}
