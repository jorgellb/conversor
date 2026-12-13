"use client";

// Vista previa en vivo de las opciones (D-318): la página tal como saldrá (con su número, su marca de agua, varias por hoja…)
// junto a las opciones, y se rehace al cambiarlas. Es la misma tarea del navegador con el mismo archivo: lo que se ve es lo
// que se descargará. Nada sale del dispositivo.
import { useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";

import { askViewer, askWorker } from "@/lib/client-runner";
import { extOf } from "@/lib/file-name";
import { LIVE_PREVIEW_MAX_MB } from "@/lib/live-preview";
import { useLiveRun } from "@/lib/use-live-run";

import { PageCanvas } from "../viewer/shared";

/** La página cabe en este recuadro, sea vertical o apaisada: el de `.live-preview-frame` en globals.css. */
const BOX_W = 240;
const BOX_H = 320;

interface Shown {
  docId: string;
  pages: { width: number; height: number }[];
}

export function LivePreview({
  slug,
  files,
  options,
  passwords,
  paused,
}: {
  slug: string;
  files: File[];
  options: Record<string, unknown>;
  passwords: Record<string, string>;
  paused: boolean;
}) {
  const t = useTranslations("tool");
  // El primer PDF y lo que no es PDF (la imagen de la marca de agua): con varios PDF, la página es la del primero.
  const inputs = useMemo(() => {
    const pdf = files.find((f) => extOf(f.name) === "pdf");
    return pdf ? [pdf, ...files.filter((f) => extOf(f.name) !== "pdf")] : null;
  }, [files]);
  const tooBig = !!inputs && inputs.reduce((sum, f) => sum + f.size, 0) > LIVE_PREVIEW_MAX_MB * 1024 * 1024;
  const live = useLiveRun(slug, inputs && !tooBig ? inputs : null, options, passwords, paused);
  const output = live.result?.outputs.find((o) => o.name.toLowerCase().endsWith(".pdf")) ?? null;
  const [shown, setShown] = useState<Shown | null>(null);
  const [opening, setOpening] = useState(false);
  const [page, setPage] = useState(0);
  const openRun = useRef(0);
  // Se cambia de documento cuando el nuevo ya está abierto (sin parpadeo) y el anterior se cierra en el siguiente cambio,
  // cuando su página ya no se está pintando.
  const docs = useRef<{ shown: string | null; old: string | null }>({ shown: null, old: null });

  useEffect(() => {
    if (!output) return;
    const id = ++openRun.current;
    setOpening(true);
    askWorker<Shown>("__open", new File([new Uint8Array(output.bytes)], output.name, { type: "application/pdf" }))
      .then((opened) => {
        if (openRun.current !== id) {
          void askViewer("__close", { docId: opened.docId }).catch(() => undefined);
          return;
        }
        if (docs.current.old) void askViewer("__close", { docId: docs.current.old }).catch(() => undefined);
        docs.current = { shown: opened.docId, old: docs.current.shown };
        setShown(opened);
        setPage((p) => Math.min(p, Math.max(0, opened.pages.length - 1)));
      })
      .catch(() => undefined)
      .finally(() => {
        if (openRun.current === id) setOpening(false);
      });
  }, [output]);

  useEffect(
    () => () => {
      openRun.current += 1;
      for (const docId of [docs.current.shown, docs.current.old])
        if (docId) void askViewer("__close", { docId }).catch(() => undefined);
    },
    [],
  );

  // Con contraseña, la vista previa sale cuando se ponga (se pide al pulsar «Empezar»).
  if (!inputs || live.error === "PASSWORD_REQUIRED" || live.error === "WRONG_PASSWORD") return null;
  if (tooBig)
    return <p className="live-preview-note muted text-sm">{t("livePreviewTooBig", { mb: LIVE_PREVIEW_MAX_MB })}</p>;
  const busy = live.busy || opening;
  const failed = !busy && (live.error !== null || (live.result !== null && !output));
  const current = shown?.pages[page];
  const width = current ? Math.min(BOX_W, (BOX_H * current.width) / current.height) : BOX_W;
  const count = shown?.pages.length ?? 0;
  return (
    <figure
      className="live-preview"
      aria-busy={busy}
      data-live-preview={busy ? "busy" : failed ? "failed" : shown ? "ready" : "pending"}
    >
      <figcaption>
        <span className="font-semibold">{t("livePreview")}</span>
        <span className="muted text-sm">
          {busy ? t("livePreviewBusy") : failed ? t("livePreviewFailed") : t("livePreviewHint")}
        </span>
      </figcaption>
      {/* El recuadro y la fila de páginas tienen su alto desde el principio: si la vista previa crece al llegar, y es más
          alta que las opciones, «Empezar» baja y un clic a medias (pulsar antes, soltar después) se pierde. */}
      <div className="live-preview-frame">
        <div
          className="live-preview-page"
          role="img"
          aria-label={t("livePreviewOf", { page: page + 1 })}
          data-stale={failed ? "" : undefined}
          style={current ? undefined : { width: Math.round(BOX_H / 1.414), height: BOX_H }}
        >
          {shown && current && (
            <PageCanvas
              docId={shown.docId}
              index={page}
              pageWidth={current.width}
              pageHeight={current.height}
              cssWidth={width}
              className="block"
            />
          )}
        </div>
      </div>
      <div className="live-preview-nav-slot">
        {count > 1 && (
          <div className="live-preview-nav">
            <button
              type="button"
              className="btn-secondary btn btn-icon"
              disabled={page === 0}
              onClick={() => setPage(page - 1)}
              aria-label={t("livePreviewPrev")}
            >
              ‹
            </button>
            <span className="text-sm tabular-nums">{t("livePreviewPage", { page: page + 1, count })}</span>
            <button
              type="button"
              className="btn-secondary btn btn-icon"
              disabled={page >= count - 1}
              onClick={() => setPage(page + 1)}
              aria-label={t("livePreviewNext")}
            >
              ›
            </button>
          </div>
        )}
      </div>
    </figure>
  );
}
