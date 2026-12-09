"use client";

// Guardar el resultado en Google Drive o Dropbox (8.2.4): solo aparecen con su flag activo y sus claves configuradas.
// Abrir desde ellos está en FileSources, con los demás orígenes (D-298).
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { saveToDrive, saveToDropbox } from "@/lib/cloud";
import { getConfig, type RuntimeConfig } from "@/lib/runtime";

function useCloud(): Pick<RuntimeConfig, "gdrive" | "dropbox"> {
  const [cfg, setCfg] = useState<Pick<RuntimeConfig, "gdrive" | "dropbox">>({ gdrive: null, dropbox: null });
  useEffect(() => {
    void getConfig()
      .then((c) => setCfg({ gdrive: c.gdrive ?? null, dropbox: c.dropbox ?? null }))
      .catch(() => undefined);
  }, []);
  return cfg;
}

export function CloudSave({ url, name, local }: { url: string; name: string; local: boolean }) {
  const t = useTranslations("cloud");
  const { gdrive, dropbox } = useCloud();
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  if (!gdrive && !dropbox) return null;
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
            void run("Google Drive", async () => saveToDrive(gdrive, await (await fetch(url)).blob(), name))
          }
        >
          {t("saveDrive")}
        </button>
      )}
      {/* Dropbox descarga el archivo desde sus servidores: solo con resultados del servidor (URL firmada de 15 minutos). */}
      {dropbox && !local && (
        <button
          type="button"
          className="btn-secondary btn"
          onClick={() => void run("Dropbox", () => saveToDropbox(dropbox.appKey, url, name))}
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
