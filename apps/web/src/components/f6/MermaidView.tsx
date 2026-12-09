"use client";

import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { ClientToolError, runInBrowser } from "@/lib/client-runner";
import { errorText } from "@/lib/error-text";
import { EXAMPLES, EXAMPLE_KEYS, draftToShow, isExample, type ExampleKey } from "@/lib/mermaid-examples";
import { MAX_CODE, MermaidSyntaxError, codeFromFile, renderMermaid } from "@/lib/mermaid-render";
import { recordUse, rememberedOptions, rememberOptions } from "@/lib/prefs";
import type { ClientSpec } from "@/lib/registry";
import { useFocusWhenLost } from "@/lib/use-focus-when-lost";

import { OptionsForm, defaultsOf } from "../OptionsForm";

type Values = Record<string, unknown>;
type Result =
  | { kind: "idle" }
  | { kind: "running" }
  | { kind: "done"; name: string; url: string; size: number; notes: string[] }
  | { kind: "error"; message: string };

const DRAFT_KEY = "mermaid-borrador";
function readDraft(): string | null {
  try {
    return window.localStorage.getItem(DRAFT_KEY);
  } catch {
    return null;
  }
}

function saveDraft(code: string): void {
  try {
    // Un ejemplo sin tocar no se guarda: si no, la página en el otro idioma lo enseñaba como borrador.
    if (isExample(code)) window.localStorage.removeItem(DRAFT_KEY);
    else window.localStorage.setItem(DRAFT_KEY, code);
  } catch {
    // Sin almacenamiento (ventana privada): el borrador no se recuerda.
  }
}

/** mermaid-a-svg y mermaid-a-png (7.13, F6-N, D-231): editor con vista previa en vivo; el worker deja el SVG autónomo o lo pinta. */
export function MermaidView({ spec }: { spec: ClientSpec }) {
  const t = useTranslations("mermaid");
  const tt = useTranslations("tool");
  const te = useTranslations("errors");
  const locale = useLocale() as "es" | "en";
  const properties = spec.schema.properties;
  const [values, setValues] = useState<Values>(() => defaultsOf(properties));
  const [code, setCode] = useState<string>(EXAMPLES[locale].flowchart);
  // Nombre del archivo que se descarga, en el idioma de la página (en /en salía «diagrama»).
  const fallbackName = locale === "en" ? "diagram" : "diagrama";
  const [name, setName] = useState(fallbackName);
  const [preview, setPreview] = useState<{ url: string; svg: string } | null>(null);
  const [problem, setProblem] = useState<{ message: string; line: number | null } | null>(null);
  const [rendering, setRendering] = useState(false);
  const [result, setResult] = useState<Result>({ kind: "idle" });
  const resultLink = useFocusWhenLost<HTMLAnchorElement>(result.kind === "done" ? result : null);
  const [status, setStatus] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const loaded = useRef(false);
  const format = spec.slug === "mermaid-a-svg" ? "svg" : "png";

  useEffect(() => {
    setValues((v) => ({ ...v, ...rememberedOptions(spec.slug) }));
    const draft = readDraft();
    if (draft) setCode(draftToShow(draft, locale));
    loaded.current = true;
  }, [spec.slug, locale]);

  // Vista previa: el mismo SVG que se exporta, al poco de dejar de escribir.
  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(async () => {
      if (loaded.current) saveDraft(code);
      setRendering(true);
      try {
        const svg = await renderMermaid(code, String(values.tema ?? "default"));
        if (cancelled) return;
        const url = URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" }));
        setPreview((old) => {
          if (old) URL.revokeObjectURL(old.url);
          return { url, svg };
        });
        setProblem(null);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof MermaidSyntaxError) {
          const message =
            err.message === "empty"
              ? t("empty")
              : err.message === "too_long"
                ? t("tooLong", { max: MAX_CODE.toLocaleString(locale) })
                : err.message === "elk"
                  ? t("elk")
                  : err.message;
          setProblem({ message, line: err.line });
        } else {
          setProblem({ message: t("failed"), line: null });
        }
      } finally {
        if (!cancelled) setRendering(false);
      }
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [code, values.tema]);

  // Al salir se liberan la vista previa y el último resultado (los de ese momento, no los del primer render).
  const urls = useRef<{ preview: string | null; result: string | null }>({ preview: null, result: null });
  useEffect(() => {
    urls.current.preview = preview?.url ?? null;
    urls.current.result = result.kind === "done" ? result.url : null;
  }, [preview, result]);
  useEffect(
    () => () => {
      if (urls.current.preview) URL.revokeObjectURL(urls.current.preview);
      if (urls.current.result) URL.revokeObjectURL(urls.current.result);
    },
    [],
  );

  async function exportDiagram() {
    if (!preview) return;
    setResult({ kind: "running" });
    try {
      const svg = new File([preview.svg], "diagrama.svg", { type: "image/svg+xml" });
      const res = await runInBrowser(spec.slug, [svg], { ...values, nombre: name }, () => {}, undefined, locale);
      rememberOptions(spec.slug, values, spec.secretFields);
      recordUse(spec.slug);
      const main = res.outputs[0];
      setResult((old) => {
        if (old.kind === "done") URL.revokeObjectURL(old.url);
        return {
          kind: "done",
          name: main.name,
          size: main.bytes.length,
          notes: res.notes,
          url: URL.createObjectURL(new Blob([new Uint8Array(main.bytes)], { type: main.mime })),
        };
      });
      setStatus(t("ready"));
    } catch (err) {
      setResult({
        kind: "error",
        message: err instanceof ClientToolError ? errorText(te, err.code, err.message) : te("INTERNAL"),
      });
    }
  }

  async function openFile(file: File | undefined) {
    if (!file) return;
    if (file.size > MAX_CODE * 4) {
      setProblem({ message: t("tooLong", { max: MAX_CODE.toLocaleString(locale) }), line: null });
      return;
    }
    setCode(codeFromFile(await file.text()));
    setName(file.name.replace(/\.[^.]+$/, "") || fallbackName);
    setStatus(t("opened", { name: file.name }));
  }

  const lines = code.split("\n").length;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="flex flex-col gap-4">
        <section aria-label={t("code")} className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor="mermaid-code" className="font-semibold">
              {t("code")}
            </label>
            <div className="flex flex-wrap gap-2">
              <label className="sr-only" htmlFor="mermaid-example">
                {t("example")}
              </label>
              <select
                id="mermaid-example"
                className="input w-auto"
                defaultValue=""
                onChange={(e) => {
                  if (e.target.value) setCode(EXAMPLES[locale][e.target.value as ExampleKey]);
                  e.target.value = "";
                }}
              >
                <option value="" disabled>
                  {t("example")}
                </option>
                {EXAMPLE_KEYS.map((k) => (
                  <option key={k} value={k}>
                    {t(`examples.${k}`)}
                  </option>
                ))}
              </select>
              <button type="button" className="btn-secondary btn" onClick={() => fileRef.current?.click()}>
                {t("open")}
              </button>
              <input
                ref={fileRef}
                type="file"
                className="sr-only"
                accept=".mmd,.mermaid,.txt,.md,text/plain,text/markdown"
                aria-label={t("open")}
                onChange={(e) => {
                  void openFile(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
            </div>
          </div>
          <textarea
            id="mermaid-code"
            data-mermaid-code
            spellCheck={false}
            value={code}
            maxLength={MAX_CODE}
            onChange={(e) => setCode(e.target.value)}
            rows={Math.min(28, Math.max(12, lines + 2))}
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? "mermaid-problem" : undefined}
            className="input font-mono text-sm leading-relaxed"
          />
          <p className="muted text-xs">{t("help")}</p>
        </section>
        <section aria-label={tt("options")}>
          <h2 className="mb-2 font-semibold">{tt("options")}</h2>
          <OptionsForm
            properties={properties}
            values={values}
            onChange={setValues}
            locale={locale}
            secretFields={spec.secretFields}
            moreLabel={t("moreOptions")}
          />
          <label className="mt-3 flex flex-col gap-1 text-sm">
            <span>{t("fileName")}</span>
            <input className="input" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
          </label>
        </section>
      </div>

      <aside className="flex flex-col gap-4 lg:sticky lg:top-[calc(var(--header-h)_+_1rem)] lg:self-start">
        <section aria-label={t("preview")} className="card flex flex-col gap-3 p-4">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold">{t("preview")}</h2>
            {rendering && <span className="muted text-xs">{t("drawing")}</span>}
          </div>
          <div
            className="flex min-h-48 items-center justify-center overflow-auto rounded border p-2"
            style={{
              background:
                values.fondo === "transparente"
                  ? "repeating-conic-gradient(#e5e7eb 0 25%, #fff 0 50%) 50% / 16px 16px"
                  : values.tema === "dark" && values.fondo !== "blanco"
                    ? "#1f2020"
                    : "#fff",
            }}
          >
            {preview && (
              <img
                src={preview.url}
                alt={t("previewAlt")}
                data-mermaid-preview
                className={`max-h-[36rem] max-w-full ${problem ? "opacity-40" : ""}`}
              />
            )}
          </div>
          {problem && (
            <p
              id="mermaid-problem"
              role="alert"
              data-mermaid-problem
              className="whitespace-pre-wrap text-sm text-danger"
            >
              {problem.line ? `${t("line", { line: problem.line })} ` : ""}
              {problem.message}
            </p>
          )}
          <p className="muted text-xs">{t("privacy")}</p>
        </section>
        <button
          type="button"
          className="btn"
          disabled={!preview || Boolean(problem) || rendering || result.kind === "running"}
          onClick={() => void exportDiagram()}
        >
          {result.kind === "running" ? t("exporting") : t(format === "svg" ? "exportSvg" : "exportPng")}
        </button>
        <div aria-live="polite" className="sr-only">
          {status}
        </div>
        {result.kind === "error" && (
          <p role="alert" className="card border-danger p-3 text-sm text-danger">
            {result.message}
          </p>
        )}
        {result.kind === "done" && (
          <section aria-label={tt("result")} className="card flex flex-col gap-3 p-4">
            <h2 className="font-semibold">{tt("result")}</h2>
            {result.notes.length > 0 && (
              <p data-mermaid-notes className="text-sm">
                {result.notes.join(" ")}
              </p>
            )}
            <a ref={resultLink} className="btn" href={result.url} download={result.name} data-mermaid-download>
              {t("download", { name: result.name })}
            </a>
          </section>
        )}
      </aside>
    </div>
  );
}
