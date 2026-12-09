"use client";

import { useLocale, useTranslations } from "next-intl";
import Link from "@/components/Link";
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";

import { available, formatBytes, timeLeft, type JobRow, type ToolMap } from "@/lib/account";
import { api } from "@/lib/api-client";
import { userToken } from "@/lib/identity";

/** Petición con la sesión de la cuenta. */
export async function mine<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const token = await userToken();
  if (!token) throw new Error("no-session");
  return api<T>(path, { ...init, token });
}

/** Datos de una parte del panel: cada una carga y falla por su cuenta (D-277), y solo al abrir su vista. */
export function useResource<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  const alive = useRef(true);
  const reload = useCallback(async () => {
    try {
      const next = await mine<T>(path);
      if (!alive.current) return;
      setData(next);
      setFailed(false);
    } catch {
      if (alive.current) setFailed(true);
    }
  }, [path]);
  useEffect(() => {
    alive.current = true;
    void reload();
    return () => {
      alive.current = false;
    };
  }, [reload]);
  return { data, failed, reload, setData };
}

export function Card({
  id,
  title,
  aside,
  children,
  className = "",
}: {
  id?: string;
  title: string;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const key = id ?? title.toLowerCase().replace(/[^a-z]+/g, "-");
  return (
    <section id={id} className={`acc-card ${className}`} aria-labelledby={`${key}-t`}>
      <div className="acc-card-head">
        <h3 id={`${key}-t`} className="acc-h2">
          {title}
        </h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

/**
 * Botón que pide confirmación en la propia página antes de algo que no se deshace (borrar, quitar, devolver), en lugar de
 * `window.confirm`: aquel cuadro sale con los botones en el idioma del navegador, no se puede leer con el diseño de la web
 * y algunos navegadores lo bloquean. Al abrirse, el foco va a «Cancelar» (lo seguro); Escape o «Cancelar» lo cierran y
 * devuelven el foco al botón. `beforeOpen` puede impedir que se abra (p. ej., la sesión es demasiado antigua).
 */
export function ConfirmButton({
  children,
  className,
  ariaLabel,
  question,
  yes,
  no,
  onConfirm,
  disabled,
  beforeOpen,
}: {
  children: ReactNode;
  className: string;
  ariaLabel?: string;
  question: string;
  yes: string;
  /** El botón que no hace nada («No, déjalo»). Lo traduce quien lo usa: el panel de administración no carga `account`. */
  no: string;
  onConfirm: () => void;
  disabled?: boolean;
  beforeOpen?: () => boolean;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  // Al cerrar, el foco vuelve al botón; si la acción lo deja desactivado mientras trabaja, en cuanto vuelva a estar activo.
  const refocus = useRef(false);
  const id = useId();
  useEffect(() => {
    if (open) {
      cancel.current?.focus();
      refocus.current = true;
    } else if (refocus.current && !disabled && trigger.current) {
      trigger.current.focus();
      refocus.current = false;
    }
  }, [open, disabled]);
  if (!open)
    return (
      <button
        ref={trigger}
        type="button"
        className={className}
        aria-label={ariaLabel}
        disabled={disabled}
        onClick={() => {
          if (!beforeOpen || beforeOpen()) setOpen(true);
        }}
      >
        {children}
      </button>
    );
  return (
    <div
      className="acc-confirm"
      role="group"
      aria-labelledby={id}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        e.stopPropagation();
        setOpen(false);
      }}
    >
      <p id={id}>{question}</p>
      <div className="acc-confirm-actions">
        <button
          type="button"
          className="btn btn-sm acc-confirm-yes"
          onClick={() => {
            setOpen(false);
            onConfirm();
          }}
        >
          {yes}
        </button>
        <button ref={cancel} type="button" className="btn-secondary btn btn-sm" onClick={() => setOpen(false)}>
          {no}
        </button>
      </div>
    </div>
  );
}

export function LoadError({ onRetry }: { onRetry: () => void }) {
  const t = useTranslations("account");
  return (
    <p role="alert" className="auth-error">
      {t("loadError")}{" "}
      <button type="button" className="underline" onClick={onRetry}>
        {t("retry")}
      </button>
    </p>
  );
}

/** Contenido de un recurso: cargando, error con «Reintentar» o los datos. */
export function Loaded<T>({
  from,
  children,
}: {
  from: { data: T | null; failed: boolean; reload: () => Promise<void> };
  children: (data: T) => ReactNode;
}) {
  const t = useTranslations("account");
  if (from.data === null)
    return from.failed ? (
      <LoadError onRetry={() => void from.reload()} />
    ) : (
      <p className="acc-loading" role="status">
        <span className="sr-only">{t("loading")}</span>
      </p>
    );
  return <>{children(from.data)}</>;
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="acc-empty">
      <p className="muted">{children}</p>
      {action}
    </div>
  );
}

export function useDates() {
  const locale = useLocale();
  const lang = locale === "en" ? "en-GB" : "es-ES";
  return {
    locale,
    lang,
    day: (iso: string) => new Date(iso).toLocaleDateString(lang, { day: "numeric", month: "short", year: "numeric" }),
    when: (iso: string) => new Date(iso).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" }),
    hour: (iso: string) => new Date(iso).toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" }),
  };
}

/** Las direcciones de descarga duran unos minutos: se pide una nueva en el momento de descargar. */
export async function downloadOutput(job: JobRow, index: number): Promise<boolean> {
  const fresh = await mine<JobRow>(`/v1/jobs/${job.id}`).catch(() => null);
  const output = fresh && available(fresh) ? fresh.outputs[index] : undefined;
  if (!output) return false;
  const a = document.createElement("a");
  a.href = output.url;
  a.download = output.name;
  a.rel = "noopener";
  a.click();
  return true;
}

const SHOWN = 3;

/** Una tarea del historial, con sus descargas mientras duren. */
export function JobItem({
  job,
  tools,
  onDelete,
  onGone,
}: {
  job: JobRow;
  tools: ToolMap;
  onDelete?: (job: JobRow) => void;
  onGone?: () => void;
}) {
  const t = useTranslations("account");
  const { locale, when } = useDates();
  const [gone, setGone] = useState(false);
  const [all, setAll] = useState(false);
  const tool = tools[job.tool];
  const open = available(job) && !gone;
  const names = job.inputs.map((i) => i.name).filter(Boolean);
  const status = job.status === "succeeded" && !open ? "expired" : job.status;
  const outputs = job.outputs.map((o, i) => ({ ...o, i }));
  const live = job.status === "queued" || job.status === "running";
  const shown = all ? outputs : outputs.slice(0, SHOWN);
  const get = async (i: number) => {
    if (await downloadOutput(job, i)) return;
    setGone(true);
    onGone?.();
  };
  return (
    <li className="acc-job" data-status={status}>
      <div className="acc-job-main">
        <p className="acc-job-title">
          {tool ? <Link href={tool.href}>{tool.name}</Link> : job.tool}
          <span className={`acc-badge acc-badge-${status}`}>
            {t.has(`status.${status}`) ? t(`status.${status}`) : status}
          </span>
        </p>
        {names.length > 0 && (
          <p className="acc-job-files" title={names.join(", ")}>
            {names.join(", ")}
          </p>
        )}
        <p className="acc-job-meta">
          {when(job.created_at)}
          {open && job.expires_at && <> · {t("expiresIn", { time: timeLeft(job.expires_at) })}</>}
          {job.status === "running" && <> · {Math.round((job.progress ?? 0) * 100)} %</>}
        </p>
        {job.status === "failed" && job.error?.message && <p className="acc-job-error">{job.error.message}</p>}
        {gone && (
          <p role="status" className="acc-job-error">
            {t("fileGone")}
          </p>
        )}
      </div>
      <div className="acc-job-actions">
        {open &&
          shown.map((o) => (
            <button
              key={o.i}
              type="button"
              className="btn-secondary btn acc-small"
              onClick={() => void get(o.i)}
              aria-label={`${t("download")} ${o.name}`}
            >
              <span className="acc-file-name">{o.name}</span>
              <span className="muted">{formatBytes(o.size, locale)}</span>
            </button>
          ))}
        {open && outputs.length > SHOWN && !all && (
          <button type="button" className="acc-link" onClick={() => setAll(true)}>
            {t("moreFiles", { n: outputs.length - SHOWN })}
          </button>
        )}
        {onDelete && status !== "expired" && (
          <ConfirmButton
            className="acc-link acc-danger"
            ariaLabel={`${live ? t("cancelTask") : t("deleteFiles")}: ${tool?.name ?? job.tool}`}
            question={live ? t("cancelConfirm") : t("deleteFilesConfirm")}
            yes={live ? t("cancelYes") : t("deleteYes")}
            no={t("confirmNo")}
            onConfirm={() => onDelete(job)}
          >
            {live ? t("cancelTask") : t("deleteFiles")}
          </ConfirmButton>
        )}
      </div>
    </li>
  );
}
