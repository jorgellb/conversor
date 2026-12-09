"use client";

// Otros orígenes del archivo, además del propio equipo (D-298): un enlace, el portapapeles y, con su flag y sus claves,
// Google Drive, Dropbox y OneDrive. Qué botones hay lo decide el servidor (FileSourcesProvider), para que la fila
// llegue pintada y no mueva la página al cargar; las claves y el código de cada servicio se piden al pulsar.
// La llevan las herramientas, los conversores y los editores y visores mientras esperan su archivo (D-299): la fila
// comprueba el formato de lo que trae, y también recoge lo que se pega con Ctrl+V.
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useEffectEvent, useId, useRef, useState } from "react";

import { ApiError } from "@/lib/api-client";
import { identityToken } from "@/lib/identity";
import { importFromUrl, normalizeLink } from "@/lib/import-url";
import { getConfig } from "@/lib/runtime";
import { solveTurnstile } from "../turnstile";
import { useFileSources } from "./FileSourcesProvider";

const ICONS = {
  link: "M9.5 6.5 11 5a3.2 3.2 0 0 1 4.5 4.5l-2 2a3.2 3.2 0 0 1-4.5 0M10.5 13.5 9 15a3.2 3.2 0 0 1-4.5-4.5l2-2a3.2 3.2 0 0 1 4.5 0",
  clipboard: "M7.5 4.5h-2a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1v-10a1 1 0 0 0-1-1h-2M7.5 3.5h5v2.5h-5z",
  cloud: "M6.2 15.5a3.7 3.7 0 0 1-.6-7.35 4.6 4.6 0 0 1 8.9 1.1 3.15 3.15 0 0 1-.4 6.25z",
} as const;

const IMAGES = new Set(["png", "jpg", "webp", "gif", "bmp", "tiff", "avif", "heic", "heif", "svg", "ico"]);
const EDITABLE = "input, textarea, select, [contenteditable]:not([contenteditable='false'])";

function extOf(name: string): string {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  return ext === "jpeg" ? "jpg" : ext === "tif" ? "tiff" : ext;
}

function Icon({ name }: { name: keyof typeof ICONS }) {
  return (
    <svg
      viewBox="0 0 20 20"
      width="16"
      height="16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={ICONS[name]} />
    </svg>
  );
}

/** `accept`: extensiones que admite quien la usa (vacío, cualquiera). Lo que no encaja no pasa y se explica aquí. */
export function FileSources({
  accept,
  multiple,
  onFiles,
  align,
}: {
  accept: string[];
  multiple: boolean;
  onFiles: (files: File[]) => void;
  align?: "start";
}) {
  const available = useFileSources();
  const t = useTranslations("cloud");
  const tt = useTranslations("tool");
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
  const linkForm = useRef<HTMLFormElement>(null);
  const linkChip = useRef<HTMLButtonElement>(null);
  const cancelLink = useRef<HTMLButtonElement>(null);
  const abort = useRef<AbortController | null>(null);
  // Mientras se descarga un enlace, el campo se desactiva y «Añadir» pasa a «Cancelar»: el foco se perdía en el <body>.
  // Ahora va a «Cancelar», y al acabar vuelve al campo (si ha fallado) o a «Enlace» (si el archivo ya está en la lista).
  const refocus = useRef<"cancel" | "input" | "chip" | null>(null);
  useEffect(() => {
    const target = refocus.current;
    if (!target) return;
    refocus.current = null;
    (target === "cancel" ? cancelLink : target === "input" ? linkInput : linkChip).current?.focus();
  });

  useEffect(() => () => abort.current?.abort(), []);

  const explain = (err: unknown, service?: string): string => {
    if (err instanceof ApiError) return err.message || (te.has(err.code) ? te(err.code) : t("linkFailed"));
    return service ? t("error", { service }) : t("linkFailed");
  };

  /** Sesión de la API: la de la cuenta o una anónima, que pide Turnstile la primera vez. */
  const token = async (): Promise<string> => {
    const config = await getConfig().catch(() => {
      throw new ApiError("NETWORK", "", 0);
    });
    return identityToken(() => {
      if (!turnstileBox.current) throw new ApiError("TURNSTILE_FAILED", "", 403);
      return solveTurnstile(turnstileBox.current, config.turnstileSiteKey, locale);
    });
  };

  const download = async (url: string, signal?: AbortSignal): Promise<File> =>
    importFromUrl(url, await token(), signal);

  const takesImages = !accept.length || accept.some((ext) => IMAGES.has(ext));

  /** Entrega lo que encaja y dice qué se queda fuera. Devuelve si ha pasado algo. */
  const deliver = (files: File[]): boolean => {
    const good = accept.length ? files.filter((f) => accept.includes(extOf(f.name))) : files;
    const bad = files.filter((f) => !good.includes(f));
    if (bad.length)
      setNote(
        tt("rejectedType", {
          names: bad.map((f) => f.name).join(", "),
          formats: accept.map((e) => e.toUpperCase()).join(", "),
        }),
      );
    if (good.length) onFiles(good);
    return good.length > 0;
  };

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
    // Solo se mueve el foco si estaba en el campo del enlace (no al pegar un enlace en cualquier sitio de la página).
    const fromForm = !!linkForm.current?.contains(document.activeElement);
    if (fromForm) refocus.current = "cancel";
    setNote("");
    setBusy(t("linkBusy"));
    setDownloading(true);
    try {
      const file = await download(url, controller.signal);
      // Si no es de un formato que valga aquí, el campo se queda abierto con el enlace para corregirlo.
      if (deliver([file])) {
        setLink("");
        setLinkOpen(false);
        if (fromForm) refocus.current = "chip";
      } else if (fromForm) refocus.current = "input";
    } catch (err) {
      if (!controller.signal.aborted) setNote(explain(err));
      if (fromForm) refocus.current = "input";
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
      // Donde no se trabaja con imágenes, una captura copiada no sirve: se mira solo si hay un enlace.
      for (const item of takesImages ? items : []) {
        const type = item.types.find((k) => k.startsWith("image/"));
        if (!type) continue;
        const blob = await item.getType(type);
        const ext = type === "image/jpeg" ? "jpg" : type.split("/")[1].split("+")[0];
        images.push(
          new File([blob], `${t("clipboardName")}${images.length ? `-${images.length + 1}` : ""}.${ext}`, { type }),
        );
      }
      if (images.length) {
        deliver(multiple ? images : images.slice(0, 1));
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
      setNote(t(takesImages ? "clipboardEmpty" : "clipboardNoLink"));
    } catch {
      setNote(t("clipboardDenied"));
    }
  };

  const fromCloud = async (service: string, pick: () => Promise<File[]>) => {
    setNote("");
    setBusy(t("cloudBusy", { service }));
    try {
      const files = await pick();
      if (files.length) deliver(files);
    } catch (err) {
      setNote(explain(err, service));
    } finally {
      setBusy(null);
    }
  };

  const drive = () =>
    fromCloud("Google Drive", async () => {
      const [{ gdrive }, cloud] = await Promise.all([getConfig(), import("@/lib/cloud")]);
      if (!gdrive) throw new Error("Google Drive");
      return cloud.pickFromDrive(gdrive, multiple);
    });
  const dropbox = () =>
    fromCloud("Dropbox", async () => {
      const [config, cloud] = await Promise.all([getConfig(), import("@/lib/cloud")]);
      if (!config.dropbox) throw new Error("Dropbox");
      return cloud.chooseFromDropbox(config.dropbox.appKey, accept, multiple);
    });
  const onedrive = () =>
    fromCloud("OneDrive", async () => {
      const [config, cloud] = await Promise.all([getConfig(), import("@/lib/cloud")]);
      if (!config.onedrive) throw new Error("OneDrive");
      return cloud.pickFromOneDrive(config.onedrive.clientId, accept, multiple, (url) => download(url));
    });

  // Ctrl+V: los archivos copiados entran como los elegidos, y un enlace pegado fuera de un campo se descarga como al
  // pulsar «Portapapeles». Un trozo de documento (texto con formato, que suele traer además una imagen) pegado en un
  // campo de texto es para el campo.
  const onPaste = useEffectEvent((e: ClipboardEvent) => {
    const data = e.clipboardData;
    if (!data || busy !== null) return;
    const inField = e.target instanceof Element && e.target.closest(EDITABLE) !== null;
    const text = data.getData("text/plain").trim();
    if (data.files.length) {
      if (inField && text && data.types.includes("text/html")) return;
      e.preventDefault();
      setNote("");
      deliver(Array.from(data.files));
    } else if (!inField && available.link && /^https?:\/\/\S+$/i.test(text) && normalizeLink(text)) {
      setLink(text);
      setLinkOpen(true);
      void addLink(text);
    }
  });
  useEffect(() => {
    const listener = (e: ClipboardEvent) => onPaste(e);
    window.addEventListener("paste", listener);
    return () => window.removeEventListener("paste", listener);
  }, []);

  const working = busy !== null;
  // Sin enlace ni nubes y donde no valen imágenes no queda ningún botón: solo se avisa de lo pegado que no encaja.
  if (!available.link && !available.dropbox && !available.gdrive && !available.onedrive && !takesImages) {
    return note ? (
      <p role="alert" className="checkout-error text-sm">
        {note}
      </p>
    ) : null;
  }
  return (
    <div className="sources" data-file-sources data-align={align}>
      <div className="sources-row" role="group" aria-label={t("sources")}>
        <span className="sources-label" aria-hidden="true">
          {t("sources")}
        </span>
        {available.dropbox && (
          <button type="button" className="source-chip" disabled={working} onClick={() => void dropbox()}>
            <Icon name="cloud" />
            Dropbox
          </button>
        )}
        {available.gdrive && (
          <button type="button" className="source-chip" disabled={working} onClick={() => void drive()}>
            <Icon name="cloud" />
            Google Drive
          </button>
        )}
        {available.onedrive && (
          <button type="button" className="source-chip" disabled={working} onClick={() => void onedrive()}>
            <Icon name="cloud" />
            OneDrive
          </button>
        )}
        {available.link && (
          <button
            ref={linkChip}
            type="button"
            className="source-chip"
            aria-expanded={linkOpen}
            aria-controls={`${id}-link`}
            disabled={working}
            onClick={() => {
              setNote("");
              setLinkOpen((open) => !open);
              if (!linkOpen) setTimeout(() => linkInput.current?.focus(), 0);
            }}
          >
            <Icon name="link" />
            {t("link")}
          </button>
        )}
        {(takesImages || available.link) && (
          <button type="button" className="source-chip" disabled={working} onClick={() => void fromClipboard()}>
            <Icon name="clipboard" />
            {t("clipboard")}
          </button>
        )}
      </div>
      {available.link && (
        <form
          ref={linkForm}
          id={`${id}-link`}
          className="source-link"
          hidden={!linkOpen}
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void addLink(link);
          }}
        >
          <label htmlFor={`${id}-url`} className="sr-only">
            {t("linkLabel")}
          </label>
          <div className="source-link-row">
            <input
              ref={linkInput}
              id={`${id}-url`}
              type="url"
              inputMode="url"
              autoComplete="off"
              spellCheck={false}
              className="field"
              placeholder="https://"
              value={link}
              onChange={(e) => setLink(e.target.value)}
              disabled={working}
              aria-describedby={`${id}-note`}
            />
            {downloading ? (
              <button
                ref={cancelLink}
                type="button"
                className="btn-secondary btn"
                onClick={() => abort.current?.abort()}
              >
                {t("linkCancel")}
              </button>
            ) : (
              <button type="submit" className="btn" disabled={working}>
                {t("linkAdd")}
              </button>
            )}
          </div>
          <p id={`${id}-note`} className="muted text-xs">
            {t("linkNote")}
          </p>
        </form>
      )}
      <div ref={turnstileBox} />
      <p role="status" className="muted text-sm">
        {busy ?? ""}
      </p>
      {note && (
        <p role="alert" className="checkout-error text-sm">
          {note}
        </p>
      )}
    </div>
  );
}
