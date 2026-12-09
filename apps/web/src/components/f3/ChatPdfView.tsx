"use client";

// chat-pdf (7.6, 6.5): se prepara el documento (texto y, si es largo, sus fragmentos con vectores, sin gastar peticiones)
// y cada pregunta gasta una petición. La respuesta llega por trozos y cita las páginas en las que se apoya.
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";

import { AiPanel, type AiReady } from "@/components/AiPanel";
import { defaultsOf, OptionsForm } from "@/components/OptionsForm";
import { api, ApiError } from "@/lib/api-client";
import { askDocument, type ChatTurn } from "@/lib/chat-client";
import { answerAnnouncement, enterSends, pageList } from "@/lib/chat-text";
import { userToken } from "@/lib/identity";
import type { ClientSpec } from "@/lib/registry";
import { runServerJob, type Phase } from "@/lib/server-job";
import { useCoarsePointer } from "@/lib/use-coarse-pointer";

import { FileSources } from "../extras/FileSources";

interface DocInfo {
  job_id: string;
  name: string;
  pages: number[];
  tokens: number;
  chunks: number;
}

interface Message extends ChatTurn {
  pending?: boolean;
  pages?: number[];
  error?: string;
}

type Prep =
  | { kind: "idle" }
  | { kind: "running"; phase: Phase }
  | { kind: "error"; message: string }
  | { kind: "ready"; info: DocInfo };

const SUGGESTIONS = ["about", "dates", "summary"] as const;

export function ChatPdfView({ spec }: { spec: ClientSpec }) {
  const t = useTranslations("chatPdf");
  const tr = useTranslations("tool");
  const locale = useLocale() as "es" | "en";
  const properties = spec.schema.properties;
  const [ai, setAi] = useState<AiReady>({ ready: false });
  const onAi = useCallback((next: AiReady) => setAi((cur) => (cur.ready === next.ready ? cur : next)), []);
  const [refresh, setRefresh] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [values, setValues] = useState<Record<string, unknown>>(() => defaultsOf(properties, locale));
  const [prep, setPrep] = useState<Prep>({ kind: "idle" });
  const [cancelled, setCancelled] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [asking, setAsking] = useState(false);
  // Lo que oye el lector de pantalla: «Respondiendo…» y, al terminar, la respuesta entera (no cada trozo).
  const [announcement, setAnnouncement] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const askAbortRef = useRef<AbortController | null>(null);
  const question = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const prepareButton = useRef<HTMLButtonElement>(null);
  const readyText = useRef<HTMLParagraphElement>(null);
  const ready = prep.kind === "ready";
  const coarse = useCoarsePointer();

  // Al salir de la página no se sigue preparando ni respondiendo para nadie.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      askAbortRef.current?.abort();
    },
    [],
  );

  // Con el documento listo el botón «Preparar» desaparece y el foco se perdía: va al cuadro de la pregunta o, en
  // táctil (donde abriría el teclado de la pantalla), al aviso de que está listo. Solo al quedar listo, no si
  // cambia el puntero.
  useEffect(() => {
    if (ready) (coarse ? readyText : question).current?.focus();
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);

  function choose(next: File | undefined) {
    if (!next || prep.kind === "running") return;
    setFile(next);
    setCancelled(false);
    if (prep.kind === "error") setPrep({ kind: "idle" });
  }

  async function prepare() {
    if (!file) return;
    const controller = new AbortController();
    abortRef.current = controller;
    setCancelled(false);
    setPrep({ kind: "running", phase: { kind: "upload", percent: 0 } });
    try {
      const token = await userToken();
      if (!token) throw new ApiError("UNAUTHORIZED", "", 401);
      const job = await runServerJob(
        spec.slug,
        [file],
        values,
        token,
        (phase) => setPrep({ kind: "running", phase }),
        controller.signal,
        { ai_consent: true },
      );
      if (job.status !== "succeeded") {
        setPrep({ kind: "error", message: job.error?.message ?? t("failed") });
        return;
      }
      const info = await api<DocInfo>(`/v1/ai/chat/${job.id}`, { token, locale });
      setMessages([]);
      setAnnouncement("");
      setPrep({ kind: "ready", info });
    } catch (err) {
      if (controller.signal.aborted) {
        setPrep({ kind: "idle" });
        setCancelled(true);
        // «Cancelar» desaparece: el foco vuelve a «Preparar» (ya activo tras pintar).
        requestAnimationFrame(() => prepareButton.current?.focus());
        return;
      }
      setPrep({ kind: "error", message: err instanceof ApiError && err.message ? err.message : t("failed") });
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
    }
  }

  function patchLast(update: (m: Message) => Message) {
    setMessages((list) => list.map((m, i) => (i === list.length - 1 ? update(m) : m)));
  }

  async function ask() {
    const text = draft.trim();
    if (!text || asking || prep.kind !== "ready") return;
    const history: ChatTurn[] = messages
      .filter((m) => !m.error && !m.pending && m.content)
      .map(({ role, content }) => ({ role, content }))
      .slice(-12);
    setMessages((list) => [
      ...list,
      { role: "user", content: text },
      { role: "assistant", content: "", pending: true },
    ]);
    setDraft("");
    setAsking(true);
    setAnnouncement(t("asking"));
    const controller = new AbortController();
    askAbortRef.current = controller;
    let answer = "";
    let pages: number[] | undefined;
    let failed = false;
    try {
      const token = await userToken();
      if (!token) throw new ApiError("UNAUTHORIZED", "", 401);
      await askDocument(
        { jobId: prep.info.job_id, question: text, history, token, locale, consent: true },
        (event) => {
          if (event.type === "delta") {
            answer += event.text;
            patchLast((m) => ({ ...m, content: m.content + event.text }));
          } else if (event.type === "done") {
            pages = event.pages;
            patchLast((m) => ({ ...m, pending: false, pages: event.pages }));
          } else if (event.type === "error") {
            failed = true;
            patchLast((m) => ({ ...m, pending: false, error: event.message }));
          }
        },
        controller.signal,
      );
      patchLast((m) => (m.pending ? { ...m, pending: false } : m));
    } catch (err) {
      failed = true;
      if (controller.signal.aborted) return;
      patchLast((m) => ({
        ...m,
        pending: false,
        error: err instanceof ApiError && err.message ? err.message : t("failed"),
      }));
    } finally {
      if (askAbortRef.current === controller) {
        askAbortRef.current = null;
        setAsking(false);
        setRefresh((n) => n + 1);
        // Un error ya se anuncia solo (role="alert" en el mensaje); una respuesta, entera y de una vez.
        setAnnouncement(
          failed
            ? ""
            : answerAnnouncement(
                { content: answer, pages },
                { assistant: t("assistant"), pages: (list) => t("pages", { pages: list }) },
              ),
        );
      }
    }
  }

  function another() {
    askAbortRef.current?.abort();
    askAbortRef.current = null;
    setAsking(false);
    setAnnouncement("");
    setPrep({ kind: "idle" });
    setMessages([]);
    setDraft("");
    setFile(null);
    // El cuadro de la conversación desaparece: el foco va a elegir el siguiente PDF.
    requestAnimationFrame(() => fileInput.current?.focus());
  }

  const status =
    prep.kind === "running"
      ? prep.phase.kind === "upload"
        ? tr("uploading", { percent: Math.round(prep.phase.percent) })
        : prep.phase.kind === "queued"
          ? tr("queued")
          : t("preparing")
      : cancelled
        ? t("cancelled")
        : "";
  // «Preparar» se desactivaba sin decir por qué.
  const blocker = !file ? t("needFile") : !ai.ready ? t("needAi") : "";

  return (
    <div className="flex flex-col gap-6" data-chat-pdf>
      <AiPanel slug={spec.slug} refresh={refresh} onChange={onAi} />
      {!ready ? (
        <section className="flex flex-col gap-4" aria-label={t("document")}>
          <div
            className="card flex flex-col items-center gap-2 dropzone p-6 text-center"
            data-dragging={dragging || undefined}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
            }}
            onDrop={(e) => {
              // Se llamaba «recuadro para soltar» pero soltar un PDF encima no hacía nada.
              e.preventDefault();
              setDragging(false);
              choose([...e.dataTransfer.files].find((f) => /\.pdf$/i.test(f.name) || f.type === "application/pdf"));
            }}
          >
            <span className="font-semibold" data-chat-file-name>
              {file ? file.name : t("choose")}
            </span>
            <label className="btn-secondary btn cursor-pointer">
              {file ? t("change") : t("pick")}
              <input
                ref={fileInput}
                type="file"
                accept=".pdf,application/pdf"
                className="sr-only"
                data-chat-file
                disabled={prep.kind === "running"}
                onChange={(e) => {
                  choose(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
            </label>
          </div>
          <FileSources accept={["pdf"]} multiple={false} onFiles={(list) => choose(list[0])} />
          <p className="muted text-xs">{t("prepareNote")}</p>
          <OptionsForm
            properties={properties}
            values={values}
            onChange={setValues}
            locale={locale}
            secretFields={spec.secretFields}
            moreLabel={tr("moreOptions")}
          />
          <div className="flex flex-wrap items-center gap-3">
            <button
              ref={prepareButton}
              type="button"
              className="btn"
              disabled={Boolean(blocker) || prep.kind === "running"}
              aria-describedby={blocker ? "chat-preparar-falta" : undefined}
              onClick={() => void prepare()}
            >
              {prep.kind === "running" ? t("preparing") : t("prepare")}
            </button>
            {prep.kind === "running" && (
              <button type="button" className="btn-secondary btn" onClick={() => abortRef.current?.abort()}>
                {tr("cancel")}
              </button>
            )}
            {/* Siempre en la página: una región que aparece ya con el texto no siempre se anuncia. */}
            <span role="status" className="text-sm">
              {status}
            </span>
          </div>
          {blocker && prep.kind !== "running" && (
            <p id="chat-preparar-falta" className="muted text-sm">
              {blocker}
            </p>
          )}
          {prep.kind === "error" && (
            <p role="alert" className="text-sm text-danger">
              {prep.message}
            </p>
          )}
        </section>
      ) : (
        <section className="flex flex-col gap-4" aria-label={t("conversation")}>
          <p ref={readyText} id="chat-listo" className="text-sm outline-none" tabIndex={-1} data-chat-ready>
            {t("ready", { name: prep.info.name, pages: pageList(prep.info.pages) })}{" "}
            <span className="muted">{prep.info.chunks ? t("modeSearch") : t("modeWhole")}</span>
          </p>
          {/* La lista no es una región viva: con la respuesta por trozos se anunciaba cada trozo. Lo anuncia el
              estado de debajo, entera al terminar. */}
          <ol className="flex flex-col gap-3" aria-label={t("conversation")} aria-busy={asking}>
            {messages.map((m, i) => (
              <li
                key={i}
                className={`card max-w-3xl min-w-0 p-3 ${m.role === "user" ? "self-end" : "self-start"}`}
                data-chat-message={m.role}
                // El fondo de marca fijo dejaba el texto claro del tema oscuro sobre un melocotón claro.
                style={m.role === "user" ? { background: "var(--accent-soft)" } : undefined}
              >
                <p className="muted mb-1 text-xs">{m.role === "user" ? t("you") : t("assistant")}</p>
                {m.content && <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{m.content}</p>}
                {m.pending && !m.content && <p className="muted">{t("thinking")}</p>}
                {m.error && (
                  <p role="alert" className="text-danger">
                    {m.error}
                  </p>
                )}
                {m.pages && m.pages.length > 0 && (
                  <p className="muted mt-1 text-xs" data-chat-pages>
                    {t("pages", { pages: pageList(m.pages) })}
                  </p>
                )}
              </li>
            ))}
          </ol>
          {messages.length === 0 && (
            <div className="flex flex-col gap-2">
              <p className="muted text-sm">{t("empty")}</p>
              <div className="flex flex-wrap gap-2">
                {SUGGESTIONS.map((s) => (
                  <button
                    key={s}
                    type="button"
                    className="btn-secondary btn text-sm"
                    onClick={() => {
                      // Solo lo escribe: cada pregunta gasta una petición y se envía a propósito.
                      setDraft(t(`suggestions.${s}`));
                      question.current?.focus();
                    }}
                  >
                    {t(`suggestions.${s}`)}
                  </button>
                ))}
              </div>
            </div>
          )}
          <p role="status" className="sr-only">
            {announcement}
          </p>
          <form
            className="flex flex-col gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void ask();
              // «Preguntar» se desactiva mientras responde y el foco se perdía: vuelve al cuadro para la siguiente.
              // En táctil no: abriría el teclado de la pantalla encima de la respuesta.
              if (!coarse) question.current?.focus();
            }}
          >
            <label className="flex flex-col gap-1">
              <span className="font-medium">{t("question")}</span>
              <textarea
                ref={question}
                className="field"
                rows={3}
                maxLength={2000}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                aria-describedby={coarse ? "chat-listo" : "chat-listo chat-intro"}
                data-chat-input
                onKeyDown={(e) => {
                  const key = { key: e.key, shiftKey: e.shiftKey, isComposing: e.nativeEvent.isComposing };
                  if (enterSends(key, coarse)) {
                    e.preventDefault();
                    void ask();
                  }
                }}
              />
            </label>
            {!coarse && (
              <p id="chat-intro" className="muted text-xs">
                {t("enterHint")}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-3">
              <button type="submit" className="btn" disabled={asking || !draft.trim() || !ai.ready}>
                {asking ? t("asking") : t("ask")}
              </button>
              <button type="button" className="btn-secondary btn" onClick={another}>
                {t("another")}
              </button>
              <span className="muted text-xs">{t("cost")}</span>
            </div>
          </form>
        </section>
      )}
    </div>
  );
}
