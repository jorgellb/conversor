"use client";

// Enviar por correo (8.2.4): solo usuarios registrados (ToolRunner la pone con la sesión ya sabida); se envía un enlace de
// 24 horas, nunca el archivo. A quién se puede enviar se pide al abrirla: con varios archivos hay una por fila.
import { useLocale, useTranslations } from "next-intl";
import { useRef, useState } from "react";

import { api, ApiError } from "@/lib/api-client";
import { userToken } from "@/lib/identity";
import { getConfig } from "@/lib/runtime";

import { solveTurnstile } from "../turnstile";

const PRO_MAX = 3;

export function MailShare({ jobId, position }: { jobId: string; position: number }) {
  const t = useTranslations("mail");
  const te = useTranslations("errors");
  const locale = useLocale() as "es" | "en";
  const [me, setMe] = useState<{ email: string; pro: boolean; token: string } | null>(null);
  const [to, setTo] = useState<string[]>([""]);
  const [state, setState] = useState<
    | { kind: "idle" | "sending" }
    | { kind: "sent"; sent: number; failed: string[] }
    | { kind: "error"; code: string; message?: string }
  >({
    kind: "idle",
  });
  const box = useRef<HTMLDivElement>(null);

  const loading = useRef(false);
  async function load() {
    if (me || loading.current) return;
    loading.current = true;
    setState({ kind: "idle" });
    try {
      const token = await userToken();
      if (!token) throw new ApiError("UNAUTHORIZED", "", 401);
      const data = await api<{ email: string | null; plan: string }>("/v1/me", { token });
      if (!data.email) throw new ApiError("FORBIDDEN", "", 403);
      setMe({ email: data.email, pro: data.plan === "pro", token });
      setTo([data.email]);
    } catch (err) {
      setState({ kind: "error", code: err instanceof ApiError ? err.code : "INTERNAL" });
    } finally {
      loading.current = false;
    }
  }

  async function send() {
    if (!me || !box.current) return;
    setState({ kind: "sending" });
    try {
      const config = await getConfig();
      const turnstile = await solveTurnstile(box.current, config.turnstileSiteKey, locale);
      const recipients = (me.pro ? to : [me.email]).map((x) => x.trim()).filter(Boolean);
      // Un correo por destinatario: si alguno no sale, el servidor dice a cuáles y los demás ya lo tienen.
      const res = await api<{ sent: number; failed?: string[] }>(`/v1/jobs/${jobId}/outputs/${position}/mail`, {
        method: "POST",
        token: me.token,
        body: { to: recipients, turnstile_token: turnstile, locale },
      });
      setState({ kind: "sent", sent: res.sent, failed: res.failed ?? [] });
    } catch (err) {
      // El servidor manda el texto ya traducido y con el motivo (límite del día, dirección no válida…).
      setState(
        err instanceof ApiError
          ? { kind: "error", code: err.code, message: err.message || undefined }
          : { kind: "error", code: "INTERNAL" },
      );
    }
  }

  return (
    <details className="w-full" onToggle={(e) => e.currentTarget.open && void load()}>
      {/* El alto del hueco que la espera en ToolRunner: sin fijarlo depende de la letra de la flecha, y movía las filas de debajo. */}
      <summary className="min-h-6 cursor-pointer text-sm font-medium">{t("title")}</summary>
      <form
        className="mt-2 flex flex-col gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <p className="muted text-sm">{t("note")}</p>
        {me?.pro ? (
          <>
            {to.map((value, i) => (
              <input
                key={i}
                // El destinatario recién añadido recibe el foco (y, con el tercero, «Añadir» desaparece).
                // oxlint-disable-next-line jsx-a11y/no-autofocus
                autoFocus={i > 0}
                className="field"
                type="email"
                required={i === 0}
                aria-label={t("recipient", { n: i + 1 })}
                value={value}
                onChange={(e) => setTo(to.map((x, j) => (j === i ? e.target.value : x)))}
              />
            ))}
            {to.length < PRO_MAX && (
              <button
                type="button"
                className="btn-secondary btn self-start px-3 py-1 text-sm"
                onClick={() => setTo([...to, ""])}
              >
                {t("add")}
              </button>
            )}
          </>
        ) : (
          me && (
            <p className="text-sm">
              {t("toSelf", { email: me.email })} <span className="muted">{t("freeNote")}</span>
            </p>
          )
        )}
        <div ref={box} />
        <button
          type="submit"
          className="btn self-start"
          disabled={!me || state.kind === "sending" || state.kind === "sent"}
        >
          {state.kind === "sending" ? t("sending") : t("send")}
        </button>
        {/* Siempre en la página: una zona que aparece ya con su texto no siempre se anuncia. */}
        <p role="status" className="text-sm">
          {state.kind !== "sent"
            ? ""
            : state.failed.length
              ? t("sentPartial", { sent: state.sent, failed: state.failed.join(", ") })
              : t("sent")}
        </p>
        {state.kind === "error" && (
          <p role="alert" className="text-sm text-danger">
            {state.message ?? (te.has(state.code) ? te(state.code) : te("INTERNAL"))}
          </p>
        )}
      </form>
    </details>
  );
}
