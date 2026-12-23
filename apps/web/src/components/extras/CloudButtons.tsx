"use client";

// Guardar el resultado en Google Drive o Dropbox (8.2.4): solo aparecen con su flag activo y sus claves configuradas.
// Abrir desde ellos está en FileSources, con los demás orígenes (D-298), y como allí: qué botones hay lo dice la página
// (salen a la vez que «Descargar», sin empujar nada después) y las claves y el código se piden al pulsar.
import { useTranslations } from "next-intl";
import { useState } from "react";

import { getConfig } from "@/lib/runtime";

import { useFileSources } from "./FileSourcesProvider";

export function CloudSave({ url, name, local }: { url: string; name: string; local: boolean }) {
  const t = useTranslations("cloud");
  const { gdrive, dropbox } = useFileSources();
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  // Dropbox descarga el archivo desde sus servidores: solo con resultados del servidor (URL firmada de 15 minutos).
  const viaDropbox = dropbox && !local;
  if (!gdrive && !viaDropbox) return null;
  const run = async (service: string, fn: () => Promise<boolean | void>) => {
    setMessage(null);
    try {
      if ((await fn()) !== false) setMessage({ ok: true, text: t("saved", { service }) });
    } catch {
      setMessage({ ok: false, text: t("error", { service }) });
    }
  };
  return (
    <span className="flex flex-wrap items-center gap-2">
      {gdrive && (
        <button
          type="button"
          className="btn-secondary btn"
          onClick={() =>
            void run("Google Drive", async () => {
              const [config, cloud, file] = await Promise.all([getConfig(), import("@/lib/cloud"), fetch(url)]);
              if (!config.gdrive) throw new Error("Google Drive");
              await cloud.saveToDrive(config.gdrive, await file.blob(), name);
            })
          }
        >
          {t("saveDrive")}
        </button>
      )}
      {viaDropbox && (
        <button
          type="button"
          className="btn-secondary btn"
          onClick={() =>
            void run("Dropbox", async () => {
              const [config, cloud] = await Promise.all([getConfig(), import("@/lib/cloud")]);
              if (!config.dropbox) throw new Error("Dropbox");
              return cloud.saveToDropbox(config.dropbox.appKey, url, name);
            })
          }
        >
          {t("saveDropbox")}
        </button>
      )}
      {message && (
        <span role={message.ok ? "status" : "alert"} className={message.ok ? "text-sm" : "text-sm text-danger"}>
          {message.text}
        </span>
      )}
    </span>
  );
}
