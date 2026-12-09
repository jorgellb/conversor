"use client";

// Vista previa del resultado (D-314): lo que ha salido se ve antes de bajarlo. La primera página de un PDF, la imagen
// (con cuadros detrás, para ver la transparencia de quitar-fondo), un reproductor para audio y vídeo y el principio de un
// texto. Lo que no se puede enseñar (un PDF con contraseña, un formato que el navegador no reproduce) se queda sin vista
// previa, sin aviso: la descarga sigue igual. Del servidor no se pide nada que pese mucho, ni con «ahorro de datos».
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { decodeText, MEDIA_TYPES, previewKind } from "@/lib/preview";
import { saveData } from "@/lib/save-data";

import { PageCanvas, useWorkerDoc } from "../viewer/shared";

/** El PDF y la imagen bajan enteros: más que esto no se descarga solo para enseñarlo. */
export const PREVIEW_MAX_BYTES = 20 * 1024 * 1024;
const TEXT_BYTES = 8192;
const TEXT_LINES = 12;

interface PreviewFile {
  name: string;
  url: string;
  size: number;
  local: boolean;
}

export function ResultPreview({ file, compact }: { file: PreviewFile; compact: boolean }) {
  const kind = previewKind(file.name);
  if (!kind) return null;
  // Audio y vídeo piden solo lo que se reproduce; con «ahorro de datos», ni los primeros datos hasta darle a reproducir.
  if (kind === "audio" || kind === "video") return <MediaPreview kind={kind} file={file} compact={compact} />;
  if (!file.local && saveData()) return null;
  if (kind === "text") return <TextPreview file={file} />;
  if (file.size > PREVIEW_MAX_BYTES) return null;
  return kind === "pdf" ? <PdfPreview file={file} compact={compact} /> : <ImagePreview file={file} compact={compact} />;
}

function PdfPreview({ file, compact }: { file: PreviewFile; compact: boolean }) {
  const t = useTranslations("result");
  const [pdf, setPdf] = useState<File | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    setFailed(false);
    fetch(file.url, { signal: abort.signal })
      .then((res) => {
        if (!res.ok) throw new Error(String(res.status));
        return res.blob();
      })
      .then((blob) => setPdf(new File([blob], file.name, { type: "application/pdf" })))
      .catch(() => {
        if (!abort.signal.aborted) setFailed(true);
      });
    return () => abort.abort();
  }, [file.url, file.name]);
  // Sin contraseña: un PDF protegido (proteger-pdf) no se abre y se queda sin vista previa.
  const { doc, error } = useWorkerDoc(pdf);
  if (failed || error) return null;
  const width = compact ? 104 : 168;
  const first = doc?.pages[0];
  return (
    <figure className="result-preview" data-preview="pdf">
      <div
        role="img"
        aria-label={t("previewFirstPage", { name: file.name })}
        className="result-preview-page"
        style={first ? undefined : { width, height: Math.round(width * 1.414) }}
      >
        {doc && first && (
          <PageCanvas
            docId={doc.id}
            index={0}
            pageWidth={first.width}
            pageHeight={first.height}
            cssWidth={width}
            className="block"
          />
        )}
      </div>
      {doc && <figcaption className="muted text-sm">{t("previewPages", { count: doc.pages.length })}</figcaption>}
    </figure>
  );
}

function ImagePreview({ file, compact }: { file: PreviewFile; compact: boolean }) {
  const t = useTranslations("result");
  const [failed, setFailed] = useState(false);
  if (failed) return null;
  return (
    <figure className="result-preview" data-preview="image">
      <img
        src={file.url}
        alt={t("previewOf", { name: file.name })}
        className="result-preview-image"
        decoding="async"
        style={{ maxHeight: compact ? 128 : 240 }}
        onError={() => setFailed(true)}
      />
    </figure>
  );
}

function MediaPreview({ kind, file, compact }: { kind: "audio" | "video"; file: PreviewFile; compact: boolean }) {
  const t = useTranslations("result");
  const [ready, setReady] = useState<{ playable: boolean; preload: "none" | "metadata" } | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const type = MEDIA_TYPES[file.name.split(".").pop()?.toLowerCase() ?? ""] ?? "";
    setReady({
      playable: document.createElement(kind).canPlayType(type) !== "",
      preload: !file.local && saveData() ? "none" : "metadata",
    });
  }, [kind, file.name, file.local]);
  if (!ready?.playable || failed) return null;
  const label = t(kind === "audio" ? "previewListen" : "previewWatch", { name: file.name });
  return (
    <figure className="result-preview" data-preview={kind}>
      {/* Es el propio resultado de la tarea: no tiene subtítulos que enlazar. */}
      {kind === "audio" ? (
        // oxlint-disable-next-line jsx-a11y/media-has-caption
        <audio controls preload={ready.preload} src={file.url} aria-label={label} onError={() => setFailed(true)} />
      ) : (
        // oxlint-disable-next-line jsx-a11y/media-has-caption
        <video
          controls
          playsInline
          preload={ready.preload}
          src={file.url}
          aria-label={label}
          onError={() => setFailed(true)}
          style={{ maxHeight: compact ? 160 : 280 }}
        />
      )}
    </figure>
  );
}

/** Los primeros bytes de un texto: con un rango si viene del servidor y, si no lo atiende, cortando la lectura. */
async function readStart(url: string, local: boolean, signal: AbortSignal): Promise<Uint8Array> {
  const res = await fetch(url, { signal, headers: local ? undefined : { Range: `bytes=0-${TEXT_BYTES - 1}` } });
  if (!res.ok || !res.body) throw new Error(String(res.status));
  const reader = res.body.getReader();
  const out = new Uint8Array(TEXT_BYTES);
  let length = 0;
  while (length < TEXT_BYTES) {
    const { done, value } = await reader.read();
    if (done) break;
    const take = Math.min(value.length, TEXT_BYTES - length);
    out.set(value.subarray(0, take), length);
    length += take;
  }
  void reader.cancel().catch(() => undefined);
  return out.subarray(0, length);
}

function TextPreview({ file }: { file: PreviewFile }) {
  const t = useTranslations("result");
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {
    const abort = new AbortController();
    readStart(file.url, file.local, abort.signal)
      .then((bytes) => {
        let lines = decodeText(bytes).split(/\r?\n/);
        // Cortado a mitad: la última línea puede estar a medias (o con medio carácter).
        const cut = file.size > bytes.length;
        if (cut && lines.length > 1) lines = lines.slice(0, -1);
        const more = cut || lines.length > TEXT_LINES;
        while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
        const shown = lines.slice(0, TEXT_LINES).join("\n");
        // Ceros: no es texto de verdad.
        setText(shown.trim() && !shown.includes("\u0000") ? (more ? `${shown}\n…` : shown) : null);
      })
      .catch(() => undefined);
    return () => abort.abort();
  }, [file.url, file.local, file.size]);
  if (!text) return null;
  return (
    <figure className="result-preview" data-preview="text">
      <pre className="result-preview-text" tabIndex={0} aria-label={t("previewStart", { name: file.name })}>
        {text}
      </pre>
    </figure>
  );
}
