"use client";

import { useTranslations } from "next-intl";
import Link from "@/components/Link";
import { useCallback, useEffect, useRef, useState } from "react";

import { LIVE, type JobRow, type ToolMap } from "@/lib/account";

import { Empty, JobItem, LoadError, mine, useDates } from "./shared";

const FILTERS = ["all", "available", "active", "failed"] as const;
type Filter = (typeof FILTERS)[number];
interface Page {
  jobs: JobRow[];
  next_cursor: string | null;
}

export function FilesView({ tools }: { tools: ToolMap }) {
  const t = useTranslations("account");
  const { locale } = useDates();
  const [filter, setFilter] = useState<Filter>("all");
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [jobs, setJobs] = useState<JobRow[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  // Solo cuenta la última petición: al escribir deprisa llegan desordenadas.
  const run = useRef(0);

  const load = useCallback(
    async (after: string | null) => {
      const id = ++run.current;
      setBusy(true);
      const params = new URLSearchParams({ limit: "20", status: filter });
      if (q) params.set("q", q);
      if (after) params.set("cursor", after);
      try {
        const page = await mine<Page>(`/v1/me/jobs?${params}`);
        if (run.current !== id) return;
        setJobs((cur) =>
          after && cur ? [...cur, ...page.jobs.filter((j) => !cur.some((c) => c.id === j.id))] : page.jobs,
        );
        setCursor(page.next_cursor);
        setFailed(false);
      } catch {
        if (run.current === id) setFailed(true);
      } finally {
        if (run.current === id) setBusy(false);
      }
    },
    [filter, q],
  );

  useEffect(() => {
    const id = window.setTimeout(() => setQ(text.trim()), 300);
    return () => window.clearTimeout(id);
  }, [text]);
  useEffect(() => {
    void load(null);
  }, [load]);
  useEffect(
    () => () => {
      run.current = -1;
    },
    [],
  );

  // Las tareas en marcha se siguen sin recargar la lista.
  const live = (jobs ?? [])
    .filter((j) => LIVE.has(j.status))
    .map((j) => j.id)
    .slice(0, 5)
    .join(",");
  useEffect(() => {
    if (!live) return;
    const id = window.setInterval(() => {
      if (document.hidden) return;
      for (const job of live.split(",")) {
        void mine<JobRow>(`/v1/jobs/${job}`).then(
          (next) => setJobs((cur) => cur?.map((j) => (j.id === next.id ? next : j)) ?? cur),
          () => undefined,
        );
      }
    }, 4000);
    return () => window.clearInterval(id);
  }, [live]);

  const remove = async (job: JobRow) => {
    if (!window.confirm(LIVE.has(job.status) ? t("cancelConfirm") : t("deleteFilesConfirm"))) return;
    try {
      await mine(`/v1/jobs/${job.id}`, { method: "DELETE" });
      setNote(LIVE.has(job.status) ? t("taskCancelled") : t("filesDeleted"));
      await load(null);
    } catch {
      setNote(t("actionError"));
    }
  };

  const filtered = filter !== "all" || q !== "";
  return (
    <section className="acc-card" aria-labelledby="vista-t">
      <div className="acc-toolbar">
        <div className="acc-segments" role="group" aria-label={t("filterLabel")}>
          {FILTERS.map((f) => (
            <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}>
              {t(`filter.${f}`)}
            </button>
          ))}
        </div>
        <input
          type="search"
          className="field acc-search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={100}
          placeholder={t("searchFiles")}
          aria-label={t("searchFiles")}
        />
      </div>
      <p className="muted text-sm">{t("filesIntro")}</p>
      <p role="status" className="acc-note">
        {note}
      </p>
      {failed && <LoadError onRetry={() => void load(null)} />}
      {!jobs ? (
        !failed && (
          <p className="acc-loading" role="status">
            <span className="sr-only">{t("loading")}</span>
          </p>
        )
      ) : jobs.length === 0 ? (
        <Empty
          action={
            !filtered && (
              <Link className="btn" href={`/${locale}`}>
                {t("seeTools")}
              </Link>
            )
          }
        >
          {filtered ? t("noMatches") : t("noJobs")}
        </Empty>
      ) : (
        <ul className="acc-jobs" aria-busy={busy}>
          {jobs.map((j) => (
            <JobItem key={`${j.id}-${j.status}`} job={j} tools={tools} onDelete={(x) => void remove(x)} />
          ))}
        </ul>
      )}
      {cursor && (
        <button type="button" className="btn-secondary btn mt-4" disabled={busy} onClick={() => void load(cursor)}>
          {t("loadMore")}
        </button>
      )}
    </section>
  );
}
