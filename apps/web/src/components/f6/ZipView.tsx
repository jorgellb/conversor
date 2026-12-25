"use client";

// crear-zip (D-470): archivos y carpetas enteras en un ZIP, con contraseña si se quiere. Todo en el navegador.
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useEffectEvent, useRef, useState } from "react";

import { formatSize, nameParts } from "@/lib/file-name";
import { recordUse } from "@/lib/prefs";
import type { ClientSpec } from "@/lib/registry";
import { useFocusWhenLost } from "@/lib/use-focus-when-lost";
import { addPicked, fromDrop, fromInput, suggestedName, toSources, zipFileName, type Picked } from "@/lib/zip-files";
import type { ZipReply, ZipRequest } from "@/workers/zip.worker";

import { FileSources } from "../extras/FileSources";
import { PasswordInput } from "../PasswordInput";

/** Con miles de archivos, la página iría a tirones y nadie los repasa uno a uno. */
const SHOWN = 100;

type State =
  | { kind: "idle" }
  | { kind: "running"; progress: number }
  | { kind: "done"; url: string; size: number }
  | { kind: "error"; message: string };

export function ZipView({ spec }: { spec: ClientSpec }) {
  const t = useTranslations("zip");
  const tt = useTranslations("tool");
  const locale = useLocale();
  const [files, setFiles] = useState<Picked[]>([]);
  const [name, setName] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [state, setState] = useState<State>({ kind: "idle" });
  const [note, setNote] = useState("");
  const [dragging, setDragging] = useState(false);
  const [folders, setFolders] = useState(false);
  const worker = useRef<Worker | null>(null);
  const chooser = useRef<HTMLInputElement>(null);
  const start = useRef<HTMLButtonElement>(null);
  const focusNext = useRef<"chooser" | "start" | null>(null);
  const link = useFocusWhenLost<HTMLAnchorElement>(state.kind === "done" ? state : null);

  const total = files.reduce((n, f) => n + f.file.size, 0);
  const fallback = t("defaultName");
  const title = name ?? suggestedName(files, fallback);
  const output = zipFileName(title, fallback);
  const running = state.kind === "running";

  // El selector de carpetas no está en todos los móviles.
  useEffect(() => setFolders("webkitdirectory" in HTMLInputElement.prototype), []);
  useEffect(() => () => worker.current?.terminate(), []);
  useEffect(() => {
    if (state.kind !== "done") return;
    const { url } = state;
    return () => void window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }, [state]);
  useEffect(() => {
    const target = focusNext.current;
    focusNext.current = null;
    if (target) (target === "chooser" ? chooser : start).current?.focus();
  });

  /** Lo que hubiera en marcha o terminado era de antes de este cambio. */
  function reset() {
    worker.current?.terminate();
    worker.current = null;
    setState({ kind: "idle" });
  }

  const add = (incoming: Picked[]) => {
    const next = addPicked(files, incoming);
    const notes = next.hidden ? [t("hidden", { count: next.hidden })] : [];
    if (!incoming.length) notes.push(t("nothing"));
    setNote(notes.join(" "));
    if (next.files.length === files.length) return;
    setFiles(next.files);
    reset();
  };

  // En toda la página, como en las demás herramientas; aquí además entran carpetas, que el selector común no sabe leer.
  const onDrop = useEffectEvent((event: DragEvent) => {
    if (event.defaultPrevented || !event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault();
    setDragging(false);
    void fromDrop(event.dataTransfer).then(add);
  });
  useEffect(() => {
    const listener = (event: DragEvent) => onDrop(event);
    document.addEventListener("drop", listener);
    return () => document.removeEventListener("drop", listener);
  }, []);

  function create() {
    reset();
    setNote("");
    setState({ kind: "running", progress: 0 });
    const next = new Worker(new URL("../../workers/zip.worker.ts", import.meta.url), { type: "module" });
    worker.current = next;
    const finish = (result: State) => {
      next.terminate();
      if (worker.current !== next) return;
      worker.current = null;
      setState(result);
    };
    next.addEventListener("message", ({ data }: MessageEvent<ZipReply>) => {
      if ("progress" in data) {
        if (worker.current === next) setState({ kind: "running", progress: data.progress });
      } else if ("zip" in data) {
        recordUse(spec.slug);
        finish({ kind: "done", url: URL.createObjectURL(data.zip), size: data.zip.size });
      } else
        finish({
          kind: "error",
          message: "unreadable" in data ? t("unreadable", { name: data.unreadable }) : t("failed"),
        });
    });
    next.addEventListener("error", () => finish({ kind: "error", message: t("failed") }));
    next.postMessage({ sources: toSources(files), password } satisfies ZipRequest);
  }

  const saved = state.kind === "done" && total ? Math.round((1 - state.size / total) * 100) : 0;
  return (
    <div className="flex flex-col gap-6">
      <div
        className="card dropzone flex flex-col items-center gap-3 p-8 text-center"
        data-dragging={dragging || undefined}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
      >
        <p className="drop-title">{t("dropTitle")}</p>
        <p className="muted">{tt("dropOr")}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <label className="btn cursor-pointer">
            {tt("choose")}
            <input
              ref={chooser}
              type="file"
              className="sr-only"
              multiple
              data-drop-anywhere
              onChange={(e) => {
                add(fromInput(e.target.files ?? []));
                e.target.value = "";
              }}
            />
          </label>
          {folders && (
            <label className="btn-secondary btn cursor-pointer">
              {t("chooseFolder")}
              <input
                type="file"
                className="sr-only"
                multiple
                webkitdirectory=""
                data-choose-folder
                onChange={(e) => {
                  add(fromInput(e.target.files ?? []));
                  e.target.value = "";
                }}
              />
            </label>
          )}
        </div>
        <FileSources accept={[]} multiple onFiles={(list) => add(fromInput(list))} />
        <p className="text-sm font-medium" style={{ color: "var(--accent-text)" }}>
          {tt("clientNotice")}
        </p>
        {note && (
          <p role="status" className="text-sm" data-zip-note>
            {note}
          </p>
        )}
      </div>

      {files.length > 0 && (
        <>
          <section aria-labelledby="zip-archivos" className="flex flex-col gap-2">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 id="zip-archivos" className="font-semibold">
                {t("summary", { count: files.length, size: formatSize(total, locale) })}
              </h2>
              <button
                type="button"
                className="link text-sm"
                disabled={running}
                onClick={() => {
                  focusNext.current = "chooser";
                  setFiles([]);
                  setName(null);
                  setNote("");
                  reset();
                }}
              >
                {t("clear")}
              </button>
            </div>
            <ul className="card flex max-h-96 flex-col divide-y overflow-y-auto" data-zip-list>
              {files.slice(0, SHOWN).map((item, i) => {
                const [head, tail] = nameParts(item.path);
                return (
                  <li key={`${item.path}\n${i}`} className="flex items-center gap-3 px-3 py-2 text-sm">
                    <span className="flex min-w-0 flex-1" title={item.path}>
                      <span className="truncate">{head}</span>
                      <span className="whitespace-pre">{tail}</span>
                    </span>
                    <span className="muted whitespace-nowrap">{formatSize(item.file.size, locale)}</span>
                    <button
                      type="button"
                      className="btn-secondary btn px-2 py-1"
                      disabled={running}
                      aria-label={t("remove", { name: item.path })}
                      onClick={() => {
                        focusNext.current = files.length === 1 ? "chooser" : "start";
                        setFiles(files.filter((_, j) => j !== i));
                        setNote("");
                        reset();
                      }}
                    >
                      <span aria-hidden="true">✕</span>
                    </button>
                  </li>
                );
              })}
              {files.length > SHOWN && (
                <li className="muted px-3 py-2 text-sm">{t("more", { count: files.length - SHOWN })}</li>
              )}
            </ul>
          </section>

          <section aria-label={tt("options")} className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1">
              <label htmlFor="zip-nombre" className="text-sm font-medium">
                {t("name")}
              </label>
              <input
                id="zip-nombre"
                className="field"
                value={title}
                maxLength={120}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="zip-contrasena" className="text-sm font-medium">
                {t("password")}
              </label>
              <PasswordInput
                id="zip-contrasena"
                show={tt("showPassword")}
                hide={tt("hidePassword")}
                autoComplete="new-password"
                aria-describedby="zip-contrasena-pista"
                maxLength={128}
                disabled={running}
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  reset();
                }}
              />
              <p id="zip-contrasena-pista" className="muted text-xs">
                {t("passwordHint")}
              </p>
            </div>
          </section>

          <div className="flex flex-wrap items-center gap-3">
            <button ref={start} type="button" className="btn" disabled={running} onClick={create}>
              {t("create")}
            </button>
            {running && (
              <button
                type="button"
                className="btn-secondary btn"
                onClick={() => {
                  focusNext.current = "start";
                  reset();
                }}
              >
                {tt("cancel")}
              </button>
            )}
          </div>
        </>
      )}

      <p role="status" className="sr-only">
        {running ? tt("running") : ""}
      </p>
      {running && (
        <div className="flex flex-col gap-2">
          <span aria-hidden="true">{tt("runningPercent", { percent: Math.round(state.progress * 100) })}</span>
          <progress className="w-full" max={1} value={state.progress || undefined} aria-label={tt("progress")} />
        </div>
      )}
      {state.kind === "error" && (
        <p role="alert" className="card border-danger p-3 text-sm text-danger">
          {state.message}
        </p>
      )}
      {state.kind === "done" && (
        <section aria-labelledby="zip-hecho" className="card flex flex-col items-start gap-3 p-4" data-zip-done>
          <h2 id="zip-hecho" className="font-semibold">
            {output}
          </h2>
          <p className="text-sm">
            {t(saved > 0 ? "smaller" : "same", { size: formatSize(state.size, locale), percent: saved })}
            {password && ` ${t("locked")}`}
          </p>
          <a ref={link} className="btn" href={state.url} download={output}>
            {t("download")}
          </a>
        </section>
      )}
    </div>
  );
}
