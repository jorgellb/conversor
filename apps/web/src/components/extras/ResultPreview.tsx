"use client";

// Vista previa del resultado (D-314): lo que ha salido se ve antes de bajarlo. La primera página de un PDF, la imagen
// (con cuadros detrás, para ver la transparencia de quitar-fondo), un reproductor para audio y vídeo y el principio de un
// texto. El recuadro lo pone ToolRunner a la vez que «Descargar», con su alto (`.result-preview`): aquí va lo de dentro,
// que nunca lo cambia. Lo que no se puede enseñar deja en su sitio una nota (PreviewNote) y la descarga sigue igual.
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { decodeText, TEXT_PREVIEW_BYTES, type PreviewKind } from "@/lib/preview";
import { saveData } from "@/lib/save-data";

import { PageCanvas, useWorkerDoc } from "../viewer/shared";
import { PreviewNote, PreviewWait } from "./PreviewNote";

const TEXT_LINES = 12;
/** Lo más que ocupa la página de un PDF, vertical o apaisada, dentro de su recuadro (globals.css). */
const PAGE_BOX = { width: 260, height: 226 };
const PAGE_BOX_COMPACT = { width: 150, height: 88 };

interface PreviewFile {
  name: string;
  url: string;
  size: number;
  local: boolean;
}

export function ResultPreview({ file, kind, compact }: { file: PreviewFile; kind: PreviewKind; compact: boolean }) {
  if (kind === "audio" || kind === "video") return <MediaPreview kind={kind} file={file} />;
  if (kind === "text") return <TextPreview file={file} />;
  return kind === "pdf" ? <PdfPreview file={file} compact={compact} /> : <ImagePreview file={file} />;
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
  const { doc, error } = useWorkerDoc(pdf);
  const first = doc?.pages[0];
  if (failed || error || (doc && !first))
    return <PreviewNote reason={error?.code === "PASSWORD_REQUIRED" ? "locked" : "unreadable"} name={file.name} />;
  if (!doc || !first) return <PreviewWait />;
  const box = compact ? PAGE_BOX_COMPACT : PAGE_BOX;
  return (
    <>
      <div role="img" aria-label={t("previewFirstPage", { name: file.name })} className="result-preview-page">
        <PageCanvas
          docId={doc.id}
          index={0}
          pageWidth={first.width}
          pageHeight={first.height}
          cssWidth={Math.round(Math.min(box.width, (box.height * first.width) / first.height))}
          className="block"
        />
      </div>
      <figcaption className="muted text-sm">{t("previewPages", { count: doc.pages.length })}</figcaption>
    </>
  );
}

function ImagePreview({ file }: { file: PreviewFile }) {
  const t = useTranslations("result");
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");
  if (state === "failed") return <PreviewNote reason="unreadable" name={file.name} />;
  return (
    <>
      {state === "loading" && <PreviewWait />}
      <img
        src={file.url}
        alt={t("previewOf", { name: file.name })}
        className="result-preview-image"
        decoding="async"
        onLoad={() => setState("ready")}
        onError={() => setState("failed")}
      />
    </>
  );
}

function MediaPreview({ kind, file }: { kind: "audio" | "video"; file: PreviewFile }) {
  const t = useTranslations("result");
  const [failed, setFailed] = useState(false);
  if (failed) return <PreviewNote reason="unplayable" name={file.name} />;
  const media = {
    controls: true,
    // Solo los primeros datos; con «ahorro de datos», ni esos hasta darle a reproducir.
    preload: !file.local && saveData() ? ("none" as const) : ("metadata" as const),
    src: file.url,
    "aria-label": t(kind === "audio" ? "previewListen" : "previewWatch", { name: file.name }),
    onError: () => setFailed(true),
  };
  // Es el propio resultado de la tarea: no tiene subtítulos que enlazar.
  // oxlint-disable-next-line jsx-a11y/media-has-caption
  return kind === "audio" ? <audio {...media} /> : <video {...media} playsInline />;
}

/** Los primeros bytes de un texto: con un rango si viene del servidor y, si no lo atiende, cortando la lectura. */
async function readStart(url: string, local: boolean, signal: AbortSignal): Promise<Uint8Array> {
  const res = await fetch(url, { signal, headers: local ? undefined : { Range: `bytes=0-${TEXT_PREVIEW_BYTES - 1}` } });
  if (!res.ok || !res.body) throw new Error(String(res.status));
  const reader = res.body.getReader();
  const out = new Uint8Array(TEXT_PREVIEW_BYTES);
  let length = 0;
  while (length < TEXT_PREVIEW_BYTES) {
    const { done, value } = await reader.read();
    if (done) break;
    const take = Math.min(value.length, TEXT_PREVIEW_BYTES - length);
    out.set(value.subarray(0, take), length);
    length += take;
  }
  void reader.cancel().catch(() => undefined);
  return out.subarray(0, length);
}

function TextPreview({ file }: { file: PreviewFile }) {
  const t = useTranslations("result");
  /** `null`, todavía leyendo; vacío, no hay nada que enseñar. */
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
        setText(shown.trim() && !shown.includes("\u0000") ? (more ? `${shown}\n…` : shown) : "");
      })
      .catch(() => {
        if (!abort.signal.aborted) setText("");
      });
    return () => abort.abort();
  }, [file.url, file.local, file.size]);
  if (text === null) return <PreviewWait />;
  if (!text) return <PreviewNote reason="unreadable" name={file.name} />;
  return (
    <pre className="result-preview-text" tabIndex={0} aria-label={t("previewStart", { name: file.name })}>
      {text}
    </pre>
  );
}
