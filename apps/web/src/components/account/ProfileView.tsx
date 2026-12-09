"use client";

import { useTranslations } from "next-intl";
import Link from "@/components/Link";
import { useCallback, useEffect, useState } from "react";

import { parseDevice } from "@/lib/account";
import { authClient } from "@/lib/auth-client";

import { PasswordField } from "../AuthParts";
import { Card, LoadError, useDates } from "./shared";

interface SessionRow {
  id: string;
  token: string;
  createdAt: Date | string;
  updatedAt: Date | string;
  expiresAt: Date | string;
  ipAddress?: string | null;
  userAgent?: string | null;
}
type Result = "" | "busy" | "ok" | "error" | "tooMany" | "stale" | "wrong" | "same";

/** Respuesta de Better Auth → resultado que se enseña. */
function resultOf(error: { status?: number; code?: string } | null | undefined): Result {
  if (!error) return "ok";
  if (error.status === 429) return "tooMany";
  if (error.code === "INVALID_PASSWORD") return "wrong";
  if (error.code === "SESSION_NOT_FRESH") return "stale";
  return "error";
}

function Status({ value, ok, onAgain }: { value: Result; ok: string; onAgain: () => void }) {
  const t = useTranslations("account");
  if (!value || value === "busy") return null;
  if (value === "ok")
    return (
      <p role="status" className="text-sm">
        {ok}
      </p>
    );
  return (
    <p role="alert" className="checkout-error text-sm">
      {value === "tooMany"
        ? t("tooMany")
        : value === "wrong"
          ? t("wrongPassword")
          : value === "same"
            ? t("sameEmail")
            : value === "stale"
              ? t("staleSession")
              : t("actionError")}
      {value === "stale" && (
        <>
          {" "}
          <button type="button" className="underline" onClick={onAgain}>
            {t("signInAgain")}
          </button>
        </>
      )}
    </p>
  );
}

function Sessions({ current, onAgain }: { current: string; onAgain: () => void }) {
  const t = useTranslations("account");
  const { when } = useDates();
  const [rows, setRows] = useState<SessionRow[] | null>(null);
  const [state, setState] = useState<Result>("");
  const load = useCallback(async () => {
    const res = await authClient.listSessions();
    if (res.error) setState(resultOf(res.error));
    else {
      setRows(res.data as SessionRow[]);
      setState("");
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  const close = async (row: SessionRow | null) => {
    setState("busy");
    const res = row ? await authClient.revokeSession({ token: row.token }) : await authClient.revokeOtherSessions();
    if (res.error) setState(resultOf(res.error));
    else {
      await load();
      setState("ok");
    }
  };
  const others = (rows ?? []).filter((r) => r.id !== current);
  return (
    <Card
      id="sesiones"
      title={t("sessions")}
      aside={
        others.length > 0 && (
          <button
            type="button"
            className="acc-link acc-danger"
            disabled={state === "busy"}
            onClick={() => void close(null)}
          >
            {t("closeOthers")}
          </button>
        )
      }
    >
      <p className="muted text-sm">{t("sessionsIntro")}</p>
      {!rows && state === "error" && <LoadError onRetry={() => void load()} />}
      {/* «Demasiados intentos» o «entra otra vez»: antes, con 429, la lista no salía y no se decía nada. */}
      {!rows && state !== "error" && <Status value={state} ok="" onAgain={onAgain} />}
      {!rows && !state && (
        <p className="acc-loading mt-3" role="status">
          <span className="sr-only">{t("loading")}</span>
        </p>
      )}
      {rows && (
        <ul className="acc-sessions">
          {[...rows]
            .sort(
              (a, b) =>
                Number(b.id === current) - Number(a.id === current) || +new Date(b.updatedAt) - +new Date(a.updatedAt),
            )
            .map((r) => {
              const { browser, os } = parseDevice(r.userAgent);
              const name = [browser, os].filter(Boolean).join(" · ") || t("unknownDevice");
              return (
                <li key={r.id}>
                  <div>
                    <p className="acc-job-title">
                      {name}
                      {r.id === current && <span className="acc-badge acc-badge-paid">{t("thisDevice")}</span>}
                    </p>
                    <p className="acc-job-meta">
                      {t("sessionSince", {
                        date: when(String(r.createdAt instanceof Date ? r.createdAt.toISOString() : r.createdAt)),
                      })}
                      {r.ipAddress ? ` · ${r.ipAddress}` : ""}
                    </p>
                  </div>
                  {r.id !== current && (
                    <button
                      type="button"
                      className="acc-link acc-danger"
                      disabled={state === "busy"}
                      onClick={() => void close(r)}
                      aria-label={`${t("closeSession")}: ${name}`}
                    >
                      {t("closeSession")}
                    </button>
                  )}
                </li>
              );
            })}
        </ul>
      )}
      {rows && (
        <div className="mt-3">
          <Status value={state} ok={t("sessionsClosed")} onAgain={onAgain} />
        </div>
      )}
    </Card>
  );
}

export function ProfileView({
  user,
  sessionId,
  onAgain,
  onUser,
}: {
  user: { name: string; email: string };
  sessionId: string;
  onAgain: () => void;
  onUser: () => void;
}) {
  const t = useTranslations("account");
  const { locale } = useDates();
  const [name, setName] = useState(user.name);
  const [nameState, setNameState] = useState<Result>("");
  const [email, setEmail] = useState("");
  const [emailState, setEmailState] = useState<Result>("");
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [others, setOthers] = useState(true);
  const [passwordState, setPasswordState] = useState<Result>("");
  const [providers, setProviders] = useState<string[] | null>(null);
  const [round, setRound] = useState(0);

  useEffect(() => {
    void authClient.listAccounts().then(
      (res) => setProviders(res.data ? res.data.map((a) => a.providerId) : ["credential"]),
      () => setProviders(["credential"]),
    );
  }, []);

  const saveName = async (e: React.FormEvent) => {
    e.preventDefault();
    setNameState("busy");
    const res = await authClient.updateUser({ name: name.trim() });
    setNameState(resultOf(res.error));
    if (!res.error) onUser();
  };
  const saveEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    if (email.trim().toLowerCase() === user.email.toLowerCase()) {
      setEmailState("same");
      return;
    }
    setEmailState("busy");
    const res = await authClient.changeEmail({
      newEmail: email.trim(),
      callbackURL: `${window.location.pathname}?correo=1#perfil`,
    });
    setEmailState(resultOf(res.error));
    if (!res.error) setEmail("");
  };
  const savePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setPasswordState("busy");
    const res = await authClient.changePassword({
      currentPassword: oldPassword,
      newPassword,
      revokeOtherSessions: others,
    });
    setPasswordState(resultOf(res.error));
    if (!res.error) {
      setOldPassword("");
      setNewPassword("");
      setRound((n) => n + 1); // la sesión de este dispositivo es otra: se vuelven a leer
      onUser();
    }
  };
  const hasPassword = providers?.includes("credential");
  const forgot = `/${locale}/${locale === "en" ? "forgot-password" : "recuperar-contrasena"}`;

  return (
    <>
      <Card id="nombre" title={t("profileTitle")}>
        <form className="acc-inline" onSubmit={(e) => void saveName(e)}>
          <label className="acc-field">
            <span>{t("name")}</span>
            <input
              className="field"
              required
              maxLength={100}
              autoComplete="name"
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setNameState("");
              }}
            />
          </label>
          <button
            type="submit"
            className="btn-secondary btn"
            disabled={nameState === "busy" || !name.trim() || name.trim() === user.name}
          >
            {t("billingSave")}
          </button>
        </form>
        <Status value={nameState} ok={t("billingSaved")} onAgain={onAgain} />
      </Card>
      <Card id="correo" title={t("emailTitle")}>
        <p className="text-sm">
          {t("emailNow")} <strong className="acc-break">{user.email}</strong>
        </p>
        <p className="muted text-sm">{t("emailIntro")}</p>
        <form className="acc-inline" onSubmit={(e) => void saveEmail(e)}>
          <label className="acc-field">
            <span>{t("newEmail")}</span>
            <input
              className="field"
              type="email"
              required
              maxLength={254}
              autoComplete="email"
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                setEmailState("");
              }}
            />
          </label>
          <button type="submit" className="btn-secondary btn" disabled={emailState === "busy"}>
            {t("changeEmail")}
          </button>
        </form>
        <Status value={emailState} ok={t("emailSent", { email: user.email })} onAgain={onAgain} />
      </Card>
      <Card id="contrasena" title={t("passwordTitle")}>
        {providers && !hasPassword && (
          <p className="text-sm">
            {t("noPassword")}{" "}
            <Link className="acc-link" href={forgot}>
              {t("setPassword")}
            </Link>
          </p>
        )}
        {hasPassword && (
          <form className="acc-stack-form" onSubmit={(e) => void savePassword(e)}>
            <PasswordField
              id="acc-old"
              label={t("oldPassword")}
              value={oldPassword}
              onChange={(v) => {
                setOldPassword(v);
                setPasswordState("");
              }}
              isNew={false}
            />
            <PasswordField
              id="acc-new"
              label={t("newPassword")}
              value={newPassword}
              onChange={(v) => {
                setNewPassword(v);
                setPasswordState("");
              }}
              isNew
            />
            <label className="acc-check">
              <input type="checkbox" checked={others} onChange={(e) => setOthers(e.target.checked)} />{" "}
              {t("closeOthersToo")}
            </label>
            <div className="flex flex-wrap items-center gap-3">
              <button type="submit" className="btn-secondary btn" disabled={passwordState === "busy"}>
                {t("changePassword")}
              </button>
              <Link className="acc-link text-sm" href={forgot}>
                {t("forgotPassword")}
              </Link>
            </div>
          </form>
        )}
        <Status value={passwordState} ok={t("passwordChanged")} onAgain={onAgain} />
      </Card>
      <Sessions key={round} current={sessionId} onAgain={onAgain} />
    </>
  );
}
