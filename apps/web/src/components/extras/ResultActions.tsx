"use client";

// Compartir y copiar el resultado (D-315). «Compartir» abre el menú del sistema (WhatsApp, correo, AirDrop…) con el archivo
// y solo sale donde el navegador sabe compartir ese tipo; «Copiar» deja en el portapapeles el texto entero o la imagen,
// para pegarlos sin bajar el archivo. Nada se descarga hasta pulsar. Van en el código de la página y se sabe a la primera
// cuáles salen: con varios archivos, un botón que llegara después partiría la fila y empujaría las de debajo.
import { useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";

import { copyKind, decodeText, fileType, SHARE_MAX_BYTES, SHARE_MAX_FILES } from "@/lib/preview";

interface ActionFile {
  name: string;
  url: string;
  size: number;
}

async function download(url: string): Promise<Blob> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(String(res.status));
  return res.blob();
}

function shareable(files: ActionFile[]): boolean {
  if (typeof navigator.share !== "function" || typeof navigator.canShare !== "function") return false;
  if (!files.length || files.length > SHARE_MAX_FILES || files.reduce((sum, f) => sum + f.size, 0) > SHARE_MAX_BYTES)
    return false;
  try {
    return navigator.canShare({ files: files.map((f) => new File([], f.name, { type: fileType(f.name) })) });
  } catch {
    return false;
  }
}

function copyable(kind: "text" | "image" | null): boolean {
  if (!kind || !window.isSecureContext || !navigator.clipboard) return false;
  const item = typeof ClipboardItem !== "undefined" && typeof navigator.clipboard.write === "function";
  if (kind === "text") return item || typeof navigator.clipboard.writeText === "function";
  return item && (typeof ClipboardItem.supports !== "function" || ClipboardItem.supports("image/png"));
}

/** El portapapeles solo admite PNG en todos los navegadores: el resto de imágenes se pasa a PNG aquí. */
async function asPng(url: string, name: string): Promise<Blob> {
  const blob = await download(url);
  if (name.toLowerCase().endsWith(".png"))
    return blob.type === "image/png" ? blob : new Blob([blob], { type: "image/png" });
  const bitmap = await createImageBitmap(blob);
  const canvas = document.createElement("canvas");
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0);
  bitmap.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob((png) => (png ? resolve(png) : reject(new Error("png"))), "image/png"),
  );
}

async function asText(url: string): Promise<string> {
  return decodeText(new Uint8Array(await (await download(url)).arrayBuffer()));
}

/**
 * Los botones de un resultado. `shareFiles` es lo que se comparte: el propio archivo o, en la fila del ZIP de «Descargar
 * todo», los archivos sueltos (el ZIP no lo acepta casi ninguna app).
 */
export function ResultActions({ file, shareFiles, all }: { file: ActionFile; shareFiles: ActionFile[]; all: boolean }) {
  const kind = all ? null : copyKind(file.name, file.size);
  const shareKey = shareFiles.map((f) => f.url).join("\n");
  // Solo se pinta en el navegador, con el resultado ya hecho. shareKey resume shareFiles: el array es nuevo en cada render.
  // oxlint-disable-next-line react-hooks/exhaustive-deps
  const able = useMemo(() => ({ share: shareable(shareFiles), copy: copyable(kind) }), [shareKey, kind]);
  if (!able.share && !able.copy) return null;
  return (
    <span className="result-actions">
      {able.share && <ShareButton key={shareKey} name={file.name} files={shareFiles} all={all} />}
      {able.copy && kind && <CopyButton key={file.url} file={file} kind={kind} />}
    </span>
  );
}

function ShareButton({ name, files, all }: { name: string; files: ActionFile[]; all: boolean }) {
  const t = useTranslations("result");
  const [status, setStatus] = useState<"idle" | "busy" | "again" | "failed">("idle");
  // Lo descargado se guarda: si hay que pulsar otra vez, sale al momento.
  const ready = useRef<File[] | null>(null);
  const label = all ? t("shareAll") : t("share");
  const share = async () => {
    if (status === "busy") return;
    const fresh = !ready.current;
    try {
      if (!ready.current) {
        setStatus("busy");
        const blobs = await Promise.all(files.map((f) => download(f.url)));
        ready.current = blobs.map((blob, i) => new File([blob], files[i].name, { type: fileType(files[i].name) }));
      }
      setStatus("idle");
      await navigator.share({ files: ready.current, ...(all ? {} : { title: name }) });
    } catch (err) {
      const code = err instanceof DOMException ? err.name : "";
      // Cerrado el menú sin elegir, o ya abierto por otra pulsación: no es un fallo.
      if (code === "AbortError" || code === "InvalidStateError") setStatus("idle");
      // La pulsación caduca si la descarga tarda (Safari, sobre todo): ya está listo para la siguiente.
      else if (code === "NotAllowedError" && fresh && ready.current) setStatus("again");
      else setStatus("failed");
    }
  };
  return (
    <>
      <button
        type="button"
        className="btn-secondary btn"
        aria-busy={status === "busy"}
        onClick={() => void share()}
        aria-label={all ? label : `${label} · ${name}`}
      >
        {status === "busy" ? t("sharing") : label}
      </button>
      {status === "again" && (
        <span role="status" className="result-action-note text-sm">
          {t("shareAgain", { action: label })}
        </span>
      )}
      {status === "failed" && (
        <span role="alert" className="result-action-note text-sm text-danger">
          {t("shareFailed")}
        </span>
      )}
    </>
  );
}

function CopyButton({ file, kind }: { file: ActionFile; kind: "text" | "image" }) {
  const t = useTranslations("result");
  const [status, setStatus] = useState<"idle" | "done" | "failed">("idle");
  useEffect(() => {
    if (status !== "done") return;
    const timer = setTimeout(() => setStatus("idle"), 4000);
    return () => clearTimeout(timer);
  }, [status]);
  const copy = async () => {
    setStatus("idle");
    try {
      // Con ClipboardItem se escribe en la misma pulsación y el contenido llega después (Safari no espera a la descarga).
      if (kind === "image") {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": asPng(file.url, file.name) })]);
      } else if (typeof ClipboardItem !== "undefined" && typeof navigator.clipboard.write === "function") {
        const text = asText(file.url).then((s) => new Blob([s], { type: "text/plain" }));
        await navigator.clipboard.write([new ClipboardItem({ "text/plain": text })]);
      } else {
        await navigator.clipboard.writeText(await asText(file.url));
      }
      setStatus("done");
    } catch {
      setStatus("failed");
    }
  };
  const label = kind === "image" ? t("copyImage") : t("copyText");
  const done = kind === "image" ? t("copiedImage") : t("copiedText");
  return (
    <>
      <button
        type="button"
        className="btn-secondary btn"
        onClick={() => void copy()}
        aria-label={`${label} · ${file.name}`}
      >
        {status === "done" ? done : label}
      </button>
      <span role="status" className="sr-only">
        {status === "done" ? done : ""}
      </span>
      {status === "failed" && (
        <span role="alert" className="result-action-note text-sm text-danger">
          {t("copyFailed")}
        </span>
      )}
    </>
  );
}
