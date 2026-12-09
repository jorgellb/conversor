"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { api } from "@/lib/api-client";
import { userToken } from "@/lib/identity";

/** Valoración de 1 a 5 e «Informar de un problema» (tabla tool_feedback). */
export function Feedback({ tool }: { tool: string }) {
  const t = useTranslations("tool");
  const [rated, setRated] = useState(false);
  const [message, setMessage] = useState("");
  const [sent, setSent] = useState(false);
  const [failed, setFailed] = useState(false);
  const [rateFailed, setRateFailed] = useState(false);
  // Al valorar o enviar desaparece el botón pulsado: el foco pasa al agradecimiento (y el lector de pantalla lo lee).
  const thanksRef = useRef<HTMLParagraphElement>(null);
  const sentRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (rated) thanksRef.current?.focus();
  }, [rated]);
  useEffect(() => {
    if (sent) sentRef.current?.focus();
  }, [sent]);
  const send = async (body: { rating?: number; message?: string }) => {
    const token = await userToken().catch(() => null);
    await api("/v1/feedback", { method: "POST", token, body: { tool, ...body } });
  };
  return (
    <section className="card mt-8 p-4" aria-label={t("rate")}>
      <p className="font-medium">{t("rate")}</p>
      {rated ? (
        <p ref={thanksRef} tabIndex={-1} className="muted outline-none">
          {t("rated")}
        </p>
      ) : (
        <div className="mt-2 flex flex-wrap gap-1" role="group" aria-label={t("rate")}>
          {[1, 2, 3, 4, 5].map((n) => (
            <button
              key={n}
              type="button"
              className="btn-secondary btn px-3 py-1"
              aria-label={t("rateStars", { n })}
              onClick={() => {
                setRated(true);
                setRateFailed(false);
                // Si no llega, vuelven las estrellas y se dice por qué, en vez de desaparecer el «gracias» sin más.
                send({ rating: n }).catch(() => {
                  setRated(false);
                  setRateFailed(true);
                });
              }}
            >
              {"★".repeat(n)}
            </button>
          ))}
        </div>
      )}
      {rateFailed && (
        <p role="alert" className="checkout-error mt-2 text-sm">
          {t("sendFailed")}
        </p>
      )}
      <details className="mt-4">
        {/* py-1: con el texto pequeño medía 20 px de alto, menos de los 24 de un objetivo táctil. */}
        <summary className="cursor-pointer py-1 text-sm">{t("report")}</summary>
        {sent ? (
          <p ref={sentRef} tabIndex={-1} className="muted mt-2 outline-none">
            {t("sent")}
          </p>
        ) : (
          <form
            className="mt-2 flex flex-col gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (message.trim()) {
                setFailed(false);
                send({ message }).then(
                  () => setSent(true),
                  () => setFailed(true),
                );
              }
            }}
          >
            <textarea
              className="field"
              rows={3}
              maxLength={2000}
              required
              value={message}
              placeholder={t("reportPlaceholder")}
              aria-label={t("report")}
              onChange={(e) => setMessage(e.target.value)}
            />
            <button className="btn self-start" type="submit">
              {t("send")}
            </button>
            {failed && (
              <p role="alert" className="checkout-error text-sm">
                {t("sendFailed")}
              </p>
            )}
          </form>
        )}
      </details>
    </section>
  );
}
