"use client";

// Vista previa en vivo de las imágenes (D-319): el original y el resultado uno encima del otro, con una barra para
// comparar, lo que pesa cada uno y sus medidas, y a tamaño real, que es donde se ve lo que se pierde al comprimir. Es la
// misma tarea del navegador con la misma imagen, rehecha al cambiar las opciones; nada sale del dispositivo.
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState, type SyntheticEvent } from "react";

import { formatSize } from "@/lib/file-name";
import { useLiveRun } from "@/lib/use-live-run";

interface Dims {
  width: number;
  height: number;
}

/** Dirección `blob:` de lo que se enseña, soltada al cambiar o al cerrar. */
function useObjectUrl(blob: Blob | null): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!blob) {
      setUrl(null);
      return;
    }
    const next = URL.createObjectURL(blob);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [blob]);
  return url;
}

/** Medidas al cargar; `false` si el navegador no sabe pintarla (TIFF en Chrome, HEIC fuera de Safari). */
function usePicture(url: string | null) {
  const [state, setState] = useState<{ url: string | null; dims: Dims | null; broken: boolean }>({
    url: null,
    dims: null,
    broken: false,
  });
  const current = state.url === url ? state : { url, dims: null, broken: false };
  return {
    dims: current.dims,
    broken: current.broken,
    onLoad: (e: SyntheticEvent<HTMLImageElement>) =>
      setState({
        url,
        dims: { width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight },
        broken: false,
      }),
    onError: () => setState({ url, dims: null, broken: true }),
  };
}

export function LiveImagePreview({
  slug,
  files,
  extra,
  options,
  passwords,
  paused,
}: {
  slug: string;
  files: File[];
  /** Lo que va con todas ellas: el logo de la marca de agua. */
  extra?: File | null;
  options: Record<string, unknown>;
  passwords: Record<string, string>;
  paused: boolean;
}) {
  const t = useTranslations("tool");
  const locale = useLocale();
  const input = files[0] ?? null;
  // Con varias imágenes, la primera: lo que pesa y cómo se ve una dice cómo saldrán las demás.
  const inputs = useMemo(() => (input ? [input, ...(extra ? [extra] : [])] : null), [input, extra]);
  const live = useLiveRun(slug, inputs, options, passwords, paused, true);
  const output = live.result?.outputs.find((o) => !o.name.toLowerCase().endsWith(".zip")) ?? null;
  const outputBlob = useMemo(
    () => (output ? new Blob([new Uint8Array(output.bytes)], { type: output.mime }) : null),
    [output],
  );
  const beforeUrl = useObjectUrl(inputs ? input : null);
  const afterUrl = useObjectUrl(outputBlob);
  const before = usePicture(beforeUrl);
  const after = usePicture(afterUrl);
  // La marca de agua puede estar en cualquier lado: se empieza por el resultado entero (D-456).
  const [split, setSplit] = useState(slug === "marca-de-agua-imagen" ? 0 : 50);
  const [actual, setActual] = useState(false);

  if (!input) return null;
  const busy = live.busy;
  const failed = !busy && live.error !== null;
  const compare = !before.broken && !!beforeUrl;
  const saving = output && input.size ? Math.min(99, Math.round((1 - output.bytes.length / input.size) * 100)) : null;
  const dims = (d: Dims | null) => (d ? ` · ${t("pixels", { width: d.width, height: d.height })}` : "");
  return (
    <figure
      className="live-image"
      aria-busy={busy}
      data-live-preview={busy ? "busy" : failed ? "failed" : output ? "ready" : "pending"}
      data-after-bytes={output?.bytes.length}
    >
      <figcaption>
        <span className="font-semibold">{t("livePreview")}</span>
        <span className="muted text-sm">
          {busy
            ? t("livePreviewBusy")
            : failed
              ? t("livePreviewFailed")
              : compare
                ? t("livePreviewCompare")
                : t("livePreviewHint")}
        </span>
      </figcaption>
      {/* El recuadro tiene su alto desde el principio, también sin imagen: si apareciera al llegar el resultado, «Empezar»
          bajaría de golpe y un clic a medias (pulsar antes, soltar después) se perdía. */}
      {(!afterUrl || after.broken) && (
        <div className="live-image-compare" data-empty="">
          {after.broken && <p className="muted text-sm">{t("livePreviewNoPicture")}</p>}
        </div>
      )}
      {afterUrl && !after.broken && (
        <div className="live-image-compare" data-actual={actual ? "" : undefined} data-stale={failed ? "" : undefined}>
          {compare && (
            <img className="live-image-before" src={beforeUrl} alt="" onLoad={before.onLoad} onError={before.onError} />
          )}
          <img
            className="live-image-after"
            src={afterUrl}
            alt={t("livePreviewImageAlt")}
            onLoad={after.onLoad}
            onError={after.onError}
            style={compare ? { clipPath: `inset(0 0 0 ${split}%)` } : undefined}
          />
          {compare && (
            <>
              <span className="live-image-divider" style={{ left: `${split}%` }} aria-hidden="true" />
              {split > 10 && (
                <span className="live-image-tag" data-side="before" aria-hidden="true">
                  {t("before")}
                </span>
              )}
              {split < 90 && (
                <span className="live-image-tag" data-side="after" aria-hidden="true">
                  {t("after")}
                </span>
              )}
              <input
                type="range"
                className="live-image-range"
                min={0}
                max={100}
                value={split}
                aria-label={t("livePreviewSplit")}
                aria-valuetext={`${split} %`}
                onChange={(e) => setSplit(Number(e.target.value))}
              />
            </>
          )}
        </div>
      )}
      <div className="live-image-stats">
        <span>
          {t("before")}: {formatSize(input.size, locale)}
          {dims(before.dims)}
        </span>
        {output && (
          <span>
            {t("after")}: {formatSize(output.bytes.length, locale)}
            {dims(after.dims)}
            {saving !== null && saving !== 0 && (
              <>
                {" "}
                ·{" "}
                <strong className={saving > 0 ? "result-saving" : undefined}>
                  {saving > 0
                    ? t("livePreviewSmaller", { percent: saving })
                    : t("livePreviewBigger", { percent: -saving })}
                </strong>
              </>
            )}
          </span>
        )}
        {afterUrl && !after.broken && (
          <button
            type="button"
            className="btn-secondary btn btn-sm"
            aria-pressed={actual}
            onClick={() => setActual(!actual)}
          >
            {t("livePreviewActual")}
          </button>
        )}
      </div>
    </figure>
  );
}
