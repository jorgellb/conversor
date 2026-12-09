"use client";

import { useLocale, useTranslations } from "next-intl";
import Link from "@/components/Link";
import { useEffect, useState } from "react";

import { authClient } from "@/lib/auth-client";
import { useEarlyInput } from "@/lib/early-input";

import { AccountAside, Notice, PasswordField, SubmitButton, authErrorKey } from "./AuthParts";

type Status = "idle" | "busy" | "error" | "tooMany" | "offline" | "invalid" | "done";

/**
 * Recuperar la contraseña (D-277): pedir el enlace y elegir la nueva. El token llega en el fragmento de la URL, que el
 * navegador no manda a ningún servidor ni aparece en los registros (como en la página del firmante, D-202).
 */
export function PasswordPage({ mode }: { mode: "forgot" | "reset" }) {
  const t = useTranslations("auth");
  const locale = useLocale();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>("idle");
  const forgot = mode === "forgot";
  const signInHref = `/${locale}/${locale === "en" ? "sign-in" : "entrar"}`;
  const forgotHref = `/${locale}/${locale === "en" ? "forgot-password" : "recuperar-contrasena"}`;

  useEarlyInput();
  useEffect(() => {
    if (forgot) return;
    const value = window.location.hash.slice(1);
    setToken(value);
    if (!/^[A-Za-z0-9_-]+$/.test(value)) setStatus("invalid");
  }, [forgot]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (status === "busy" || (!forgot && token === null)) return;
    setStatus("busy");
    const res = forgot
      ? await authClient.requestPasswordReset({
          email,
          redirectTo: `/${locale}/${locale === "en" ? "new-password" : "nueva-contrasena"}`,
        })
      : await authClient.resetPassword({ newPassword: password, token: token ?? "" });
    if (!res.error) setStatus("done");
    else setStatus(res.error.code === "INVALID_TOKEN" ? "invalid" : authErrorKey(res.error));
  };

  const over = status === "done" || status === "invalid";
  return (
    <div className="auth">
      <div className="auth-main">
        {!over && (
          <>
            <header>
              <p className="eyebrow">{t("signInEyebrow")}</p>
              <h1 className="auth-title">{forgot ? t("forgotTitle") : t("resetTitle")}</h1>
              <p className="auth-lead">{forgot ? t("forgotLead") : t("resetLead")}</p>
            </header>
            <form className="auth-form" onSubmit={(e) => void submit(e)}>
              {forgot ? (
                <div className="auth-field">
                  <label htmlFor="auth-email">{t("email")}</label>
                  <input
                    id="auth-email"
                    className="field"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    autoComplete="email"
                    placeholder={t("emailPlaceholder")}
                  />
                </div>
              ) : (
                <PasswordField label={t("newPassword")} value={password} onChange={setPassword} isNew />
              )}
              <SubmitButton busy={status === "busy" || (!forgot && token === null)}>
                {forgot ? t("forgotSubmit") : t("resetSubmit")}
              </SubmitButton>
            </form>
          </>
        )}

        <div role="status" aria-live="polite">
          {(status === "error" || status === "tooMany" || status === "offline") && (
            <p className="auth-error">{t(status)}</p>
          )}
          {status === "invalid" && <Notice title={t("invalidTitle")} text={t("invalidText")} />}
          {status === "done" &&
            (forgot ? (
              <Notice title={t("sentTitle")} text={t("forgotSent")} email={email} hint={t("sentHint")} />
            ) : (
              <Notice title={t("resetDoneTitle")} text={t("resetDone")} />
            ))}
        </div>

        {status === "invalid" && (
          <Link className="btn auth-again" href={forgotHref}>
            {t("askAgain")}
          </Link>
        )}
        {status === "done" && !forgot && (
          <Link className="btn auth-again" href={signInHref}>
            {t("submitSignIn")}
          </Link>
        )}
        {!(status === "done" && !forgot) && (
          <p className="auth-switch">
            <Link href={signInHref}>{t("backToSignIn")}</Link>
          </p>
        )}
      </div>
      <AccountAside />
    </div>
  );
}
