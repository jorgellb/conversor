"use client";

// Otros orígenes del archivo, además del propio equipo (D-298): un enlace, el portapapeles y, con su flag y sus claves,
// Google Drive, Dropbox y OneDrive. Qué botones hay lo decide el servidor (`available`), para que la fila llegue pintada
// y no mueva la página al cargar; las claves y el código de cada servicio se piden al pulsar.
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useId, useRef, useState } from "react";

import { ApiError } from "@/lib/api-client";
import type { FileSourcesAvailable } from "@/lib/cloud-config";
import { identityToken } from "@/lib/identity";
import { importFromUrl, normalizeLink } from "@/lib/import-url";
import { getConfig } from "@/lib/runtime";
import { solveTurnstile } from "../turnstile";

const ICONS = {
  link: "M9.5 6.5 11 5a3.2 3.2 0 0 1 4.5 4.5l-2 2a3.2 3.2 0 0 1-4.5 0M10.5 13.5 9 15a3.2 3.2 0 0 1-4.5-4.5l2-2a3.2 3.2 0 0 1 4.5 0",
  clipboard: "M7.5 4.5h-2a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1v-10a1 1 0 0 0-1-1h-2M7.5 3.5h5v2.5h-5z",
  cloud: "M6.2 15.5a3.7 3.7 0 0 1-.6-7.35 4.6 4.6 0 0 1 8.9 1.1 3.15 3.15 0 0 1-.4 6.25z",
} as const;

function Icon({ name }: { name: keyof typeof ICONS }) {
  return (
    <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  );
}

export function FileSources({ available, accept, multiple, onFiles }: {
  available: FileSourcesAvailable; accept: string[]; multiple: boolean; onFiles: (files: File[]) => void;
}) {
  const t = useTranslations("cloud");
  const te = useTranslations("errors");
  const locale = useLocale();
  const id = useId();
  const [linkOpen, setLinkOpen] = useState(false);
  const [link, setLink] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [note, setNote] = useState("");
  const turnstileBox = useRef<HTMLDivElement>(null);
  const linkInput = useRef<HTMLInputElement>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  const explain = (err: unknown, service?: string): string => {
    if (err instanceof ApiError) return err.message || (te.has(err.code) ? te(err.code) : t("linkFailed"));
    return service ? t("error", { service }) : t("linkFailed");
  };

  /** Sesión de la API: la de la cuenta o una anónima, que pide Turnstile la primera vez. */
  const token = async (): Promise<string> => {
    const config = await getConfig().catch(() => { throw new ApiError("NETWORK", "", 0); });
    return identityToken(() => {
      if (!turnstileBox.current) throw new ApiError("TURNSTILE_FAILED", "", 403);
      return solveTurnstile(turnstileBox.current, config.turnstileSiteKey, locale);
    });
  };

  const download = async (url: string, signal?: AbortSignal): Promise<File> => importFromUrl(url, await token(), signal);

  const addLink = async (text: string) => {
    const url = normalizeLink(text);
    if (!url) {
      setNote(t("linkInvalid"));
      linkInput.current?.focus();
      return;
    }
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    setNote("");
    setBusy(t("linkBusy"));
    setDownloading(true);
    try {
      const file = await download(url, controller.signal);
      onFiles([file]);
      setLink("");
      setLinkOpen(false);
    } catch (err) {
      if (!controller.signal.aborted) setNote(explain(err));
    } finally {
      if (abort.current === controller) {
        abort.current = null;
        setBusy(null);
        setDownloading(false);
      }
    }
  };

  const fromClipboard = async () => {
    setNote("");
    if (!navigator.clipboard?.read) {
      setNote(t("clipboardDenied"));
      return;
    }
    try {
      const items = await navigator.clipboard.read();
      const images: File[] = [];
      for (const item of items) {
        const type = item.types.find((k) => k.startsWith("image/"));
        if (!type) continue;
        const blob = await item.getType(type);
        const ext = type === "image/jpeg" ? "jpg" : type.split("/")[1].split("+")[0];
        images.push(new File([blob], `${t("clipboardName")}${images.length ? `-${images.length + 1}` : ""}.${ext}`, { type }));
      }
      if (images.length) {
        onFiles(multiple ? images : images.slice(0, 1));
        return;
      }
      for (const item of items) {
        if (!item.types.includes("text/plain")) continue;
        const text = (await (await item.getType("text/plain")).text()).trim();
        if (available.link && /^https?:\/\/\S+$/i.test(text) && normalizeLink(text)) {
          // Un enlace copiado: se enseña en su campo y se descarga, como si se hubiera escrito.
          setLink(text);
          setLinkOpen(true);
          await addLink(text);
          return;
        }
      }
      setNote(t("clipboardEmpty"));
    } catch {
      setNote(t("clipboardDenied"));
    }
  };

  const fromCloud = async (service: string, pick: () => Promise<File[]>) => {
    setNote("");
    setBusy(t("cloudBusy", { service }));
    try {
      const files = await pick();
      if (files.length) onFiles(files);
    } catch (err) {
      setNote(explain(err, service));
    } finally {
      setBusy(null);
    }
  };

  const drive = () => fromCloud("Google Drive", async () => {
    const [{ gdrive }, cloud] = await Promise.all([getConfig(), import("@/lib/cloud")]);
    if (!gdrive) throw new Error("Google Drive");
    return cloud.pickFromDrive(gdrive, multiple);
  });
  const dropbox = () => fromCloud("Dropbox", async () => {
    const [config, cloud] = await Promise.all([getConfig(), import("@/lib/cloud")]);
    if (!config.dropbox) throw new Error("Dropbox");
    return cloud.chooseFromDropbox(config.dropbox.appKey, accept, multiple);
  });
  const onedrive = () => fromCloud("OneDrive", async () => {
    const [config, cloud] = await Promise.all([getConfig(), import("@/lib/cloud")]);
    if (!config.onedrive) throw new Error("OneDrive");
    return cloud.pickFromOneDrive(config.onedrive.clientId, accept, multiple, (url) => download(url));
  });

  const working = busy !== null;
  return (
    <div className="sources" data-file-sources>
      <div className="sources-row" role="group" aria-label={t("sources")}>
        <span className="sources-label" aria-hidden="true">{t("sources")}</span>
        {available.dropbox && <button type="button" className="source-chip" disabled={working} onClick={() => void dropbox()}><Icon name="cloud" />Dropbox</button>}
        {available.gdrive && <button type="button" className="source-chip" disabled={working} onClick={() => void drive()}><Icon name="cloud" />Google Drive</button>}
        {available.onedrive && <button type="button" className="source-chip" disabled={working} onClick={() => void onedrive()}><Icon name="cloud" />OneDrive</button>}
        {available.link && (
          <button type="button" className="source-chip" aria-expanded={linkOpen} aria-controls={`${id}-link`} disabled={working}
            onClick={() => { setNote(""); setLinkOpen((open) => !open); if (!linkOpen) setTimeout(() => linkInput.current?.focus(), 0); }}>
            <Icon name="link" />{t("link")}
          </button>
        )}
        <button type="button" className="source-chip" disabled={working} onClick={() => void fromClipboard()}>
          <Icon name="clipboard" />{t("clipboard")}
        </button>
      </div>
      {available.link && (
        <form id={`${id}-link`} className="source-link" hidden={!linkOpen} noValidate
          onSubmit={(e) => { e.preventDefault(); void addLink(link); }}>
          <label htmlFor={`${id}-url`} className="sr-only">{t("linkLabel")}</label>
          <div className="source-link-row">
            <input ref={linkInput} id={`${id}-url`} type="url" inputMode="url" autoComplete="off" spellCheck={false} className="field" placeholder="https://"
              value={link} onChange={(e) => setLink(e.target.value)} disabled={working} aria-describedby={`${id}-note`} />
            {downloading
              ? <button type="button" className="btn-secondary btn" onClick={() => abort.current?.abort()}>{t("linkCancel")}</button>
              : <button type="submit" className="btn" disabled={working}>{t("linkAdd")}</button>}
          </div>
          <p id={`${id}-note`} className="muted text-xs">{t("linkNote")}</p>
        </form>
      )}
      <div ref={turnstileBox} />
      <p role="status" className="muted text-sm">{busy ?? ""}</p>
      {note && <p role="alert" className="checkout-error text-sm">{note}</p>}
    </div>
  );
}
