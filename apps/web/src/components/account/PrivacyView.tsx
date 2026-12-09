"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";

import type { Overview, Retention } from "@/lib/account";

import { Card, ConfirmButton, Loaded, mine, useDates, useResource } from "./shared";

const CHOICES = [1, 3, 6, 12, 24, 72, 168];

export function PrivacyView({
  account,
  canDelete,
  onDelete,
  onAgain,
  deleteState,
}: {
  account: unknown;
  /** Si la sesión aún permite borrar la cuenta; si no, avisa y no se pregunta nada. */
  canDelete: () => boolean;
  onDelete: () => void;
  onAgain: () => void;
  deleteState: "" | "busy" | "stale" | "error";
}) {
  const t = useTranslations("account");
  const { locale } = useDates();
  const overview = useResource<Overview>("/v1/me/overview");
  const [retention, setRetention] = useState<Retention | null>(null);
  const [note, setNote] = useState<{ where: "keep" | "clear" | "export"; text: string; bad?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  const act = async (where: "keep" | "clear" | "export", run: () => Promise<string>, failed = t("actionError")) => {
    setBusy(true);
    setNote(null);
    try {
      const text = await run();
      setNote({ where, text });
    } catch {
      setNote({ where, text: failed, bad: true });
    } finally {
      setBusy(false);
    }
  };
  const keep = (value: string) =>
    void act("keep", async () => {
      const res = await mine<{ retention: Retention }>("/v1/me/settings", {
        method: "PUT",
        body: { retention_hours: value ? Number(value) : null },
      });
      setRetention(res.retention);
      return t("retentionSaved", { hours: res.retention.hours });
    });
  const clear = (scope: "files" | "history") => {
    void act("clear", async () => {
      const res = await mine<{ cleared: number }>(`/v1/me/jobs?scope=${scope}`, { method: "DELETE" });
      return t(scope === "files" ? "clearedFiles" : "clearedHistory", { n: res.cleared });
    });
  };
  const exportData = () =>
    void act(
      "export",
      async () => {
        const data = await mine<unknown>("/v1/me/export");
        const url = URL.createObjectURL(
          new Blob([JSON.stringify({ cuenta: account, api: data }, null, 2)], { type: "application/json" }),
        );
        const a = document.createElement("a");
        a.href = url;
        a.download = locale === "en" ? "my-data.json" : "mis-datos.json";
        a.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
        return t("exported");
      },
      t("exportError"),
    );
  const say = (where: string) =>
    note?.where === where && (
      <p role={note.bad ? "alert" : "status"} className={`mt-3 text-sm ${note.bad ? "checkout-error" : ""}`}>
        {note.text}
      </p>
    );

  return (
    <>
      <Card id="conservacion" title={t("retentionTitle")}>
        <p className="muted text-sm">{t("retentionIntro")}</p>
        <Loaded from={overview}>
          {(o) => {
            const r = retention ?? o.retention;
            const options = CHOICES.filter((h) => h < r.max);
            return (
              <label className="acc-field mt-3 max-w-xs">
                <span>{t("retentionLabel")}</span>
                <select
                  className="field"
                  disabled={busy}
                  value={r.wanted && options.includes(r.wanted) ? String(r.wanted) : ""}
                  onChange={(e) => keep(e.target.value)}
                >
                  <option value="">{t("retentionPlan", { hours: r.max })}</option>
                  {options.map((h) => (
                    <option key={h} value={h}>
                      {t("retentionHours", { hours: h })}
                    </option>
                  ))}
                </select>
              </label>
            );
          }}
        </Loaded>
        {say("keep")}
      </Card>
      <Card id="borrar" title={t("clearTitle")}>
        <p className="muted text-sm">{t("clearIntro")}</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <ConfirmButton
            className="btn-secondary btn"
            disabled={busy}
            question={t("clearFilesConfirm")}
            yes={t("deleteYes")}
            no={t("confirmNo")}
            onConfirm={() => clear("files")}
          >
            {t("clearFiles")}
          </ConfirmButton>
          <ConfirmButton
            className="btn-secondary btn"
            disabled={busy}
            question={t("clearHistoryConfirm")}
            yes={t("clearHistoryYes")}
            no={t("confirmNo")}
            onConfirm={() => clear("history")}
          >
            {t("clearHistory")}
          </ConfirmButton>
        </div>
        {say("clear")}
      </Card>
      <Card id="datos" title={t("exportTitle")}>
        <p className="muted text-sm">{t("exportIntro")}</p>
        <button type="button" className="btn-secondary btn mt-3" disabled={busy} onClick={exportData}>
          {t("export")}
        </button>
        {say("export")}
      </Card>
      <Card id="eliminar" title={t("deleteTitle")} className="acc-card-danger">
        <p className="muted text-sm">{t("privacyText")}</p>
        <div className="mt-3">
          <ConfirmButton
            className="btn-secondary btn acc-danger"
            disabled={deleteState === "busy"}
            beforeOpen={canDelete}
            question={t("deleteConfirm")}
            yes={t("deleteAccountYes")}
            no={t("confirmNo")}
            onConfirm={onDelete}
          >
            {t("delete")}
          </ConfirmButton>
        </div>
        <div role="status">
          {deleteState === "stale" && (
            <p className="checkout-error mt-3 text-sm">
              {t("deleteStale")}{" "}
              <button type="button" className="underline" onClick={onAgain}>
                {t("signInAgain")}
              </button>
            </p>
          )}
          {deleteState === "error" && <p className="checkout-error mt-3 text-sm">{t("deleteError")}</p>}
        </div>
      </Card>
    </>
  );
}
