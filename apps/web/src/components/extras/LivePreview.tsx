"use client";

// Vista previa en vivo de las opciones (D-318): la página tal como saldrá (con su número, su marca de agua, varias por hoja…)
// junto a las opciones, y se rehace al cambiarlas. Es la misma tarea del navegador con el mismo archivo: lo que se ve es lo
// que se descargará. Nada sale del dispositivo.
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { askViewer, askWorker, ClientToolError, runInBrowser } from "@/lib/client-runner";
import { extOf } from "@/lib/file-name";
import { LIVE_PREVIEW_MAX_MB } from "@/lib/live-preview";

import { PageCanvas } from "../viewer/shared";

/** Espera a que se deje de escribir o de mover un control antes de rehacerla. */
const DEBOUNCE_MS = 450;
/** La página cabe en este recuadro (CSS), sea vertical o apaisada. */
const BOX_W = 240;
const BOX_H = 320;

interface Shown {
  docId: string;
  pages: { width: number; height: number }[];
}

export function LivePreview({ slug, files, options, passwords, paused }: {
  slug: string;
  files: File[];
  options: Record<string, unknown>;
  passwords: Record<string, string>;
  paused: boolean;
}) {
  const t = useTranslations("tool");
  const locale = useLocale();
  const pdf = files.find((f) => extOf(f.name) === "pdf");
  // El primer PDF y lo que no es PDF (la imagen de la marca de agua): con varios PDF, la página es la del primero.
  const inputs = pdf ? [pdf, ...files.filter((f) => extOf(f.name) !== "pdf")] : [];
  const tooBig = inputs.reduce((sum, f) => sum + f.size, 0) > LIVE_PREVIEW_MAX_MB * 1024 * 1024;
  const optionsKey = JSON.stringify(options);
  const [shown, setShown] = useState<Shown | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [locked, setLocked] = useState(false);
  const [page, setPage] = useState(0);
  const run = useRef(0);
  // Se cambia de documento cuando el nuevo ya está abierto (sin parpadeo) y el anterior se cierra en el siguiente cambio,
  // cuando su página ya no se está pintando.
  const docs = useRef<{ shown: string | null; old: string | null }>({ shown: null, old: null });

  useEffect(() => {
    if (!pdf || tooBig || paused) return;
    const id = ++run.current;
    setBusy(true);
    const timer = setTimeout(() => {
      void (async () => {
        try {
          const result = await runInBrowser(slug, inputs, JSON.parse(optionsKey) as Record<string, unknown>, () => undefined, passwords, locale);
          const out = result.outputs.find((o) => o.name.toLowerCase().endsWith(".pdf"));
          if (!out) throw new Error("sin PDF");
          const opened = await askWorker<Shown>("__open", new File([new Uint8Array(out.bytes)], out.name, { type: "application/pdf" }));
          if (run.current !== id) {
            void askViewer("__close", { docId: opened.docId }).catch(() => undefined);
            return;
          }
          if (docs.current.old) void askViewer("__close", { docId: docs.current.old }).catch(() => undefined);
          docs.current = { shown: opened.docId, old: docs.current.shown };
          setShown({ docId: opened.docId, pages: opened.pages });
          setPage((p) => Math.min(p, Math.max(0, opened.pages.length - 1)));
          setFailed(false);
          setLocked(false);
        } catch (err) {
          if (run.current !== id) return;
          // Con contraseña, la vista previa sale cuando se ponga (se pide al pulsar «Empezar»).
          if (err instanceof ClientToolError && (err.code === "PASSWORD_REQUIRED" || err.code === "WRONG_PASSWORD")) setLocked(true);
          else setFailed(true);
        } finally {
          if (run.current === id) setBusy(false);
        }
      })();
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // `inputs` se deriva de `files`, y las opciones van por su texto: el objeto es nuevo en cada render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, files, optionsKey, passwords, locale, tooBig, paused]);

  useEffect(() => () => {
    run.current += 1;
    for (const docId of [docs.current.shown, docs.current.old]) if (docId) void askViewer("__close", { docId }).catch(() => undefined);
  }, []);

  if (!pdf || locked) return null;
  if (tooBig) return <p className="live-preview-note muted text-sm">{t("livePreviewTooBig", { mb: LIVE_PREVIEW_MAX_MB })}</p>;
  const current = shown?.pages[page];
  const width = current ? Math.min(BOX_W, (BOX_H * current.width) / current.height) : BOX_W;
  const count = shown?.pages.length ?? 0;
  return (
    <figure className="live-preview" aria-busy={busy} data-live-preview={busy ? "busy" : failed ? "failed" : shown ? "ready" : "pending"}>
      <figcaption>
        <span className="font-semibold">{t("livePreview")}</span>
        <span className="muted text-sm">{busy ? t("livePreviewBusy") : failed ? t("livePreviewFailed") : t("livePreviewHint")}</span>
      </figcaption>
      <div className="live-preview-page" role="img" aria-label={t("livePreviewOf", { page: page + 1 })}
        data-stale={failed ? "" : undefined} style={current ? undefined : { width: BOX_W, height: Math.round(BOX_W * 1.414) }}>
        {shown && current && (
          <PageCanvas docId={shown.docId} index={page} pageWidth={current.width} pageHeight={current.height} cssWidth={width} className="block" />
        )}
      </div>
      {count > 1 && (
        <div className="live-preview-nav">
          <button type="button" className="btn-secondary btn btn-icon" disabled={page === 0} onClick={() => setPage(page - 1)}
            aria-label={t("livePreviewPrev")}>‹</button>
          <span className="text-sm tabular-nums">{t("livePreviewPage", { page: page + 1, count })}</span>
          <button type="button" className="btn-secondary btn btn-icon" disabled={page >= count - 1} onClick={() => setPage(page + 1)}
            aria-label={t("livePreviewNext")}>›</button>
        </div>
      )}
    </figure>
  );
}
