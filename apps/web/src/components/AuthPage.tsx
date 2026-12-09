"use client";

import { useLocale, useTranslations } from "next-intl";
import Link from "@/components/Link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { authClient } from "@/lib/auth-client";
import { safeReturn } from "@/lib/billing";
import { useEarlyInput } from "@/lib/early-input";
import { getConfig } from "@/lib/runtime";

import { AccountAside, MailMark, Notice, PasswordField, SubmitButton, authErrorKey } from "./AuthParts";

/** Límites que se comparan al crear la cuenta: los calcula el servidor para no traer el registro al navegador. */
export type AuthLimits = {
  key: "light" | "maxFile" | "files" | "pdfPages" | "retention";
  anon: string;
  free: string;
}[];

type Status = "idle" | "badLink" | "busy" | "error" | "tooMany" | "offline" | "check" | "magic" | "unverified";
const NOTICES: Partial<Record<Status, "checkEmail" | "magicSent" | "unverified">> = {
  check: "checkEmail",
  magic: "magicSent",
  unverified: "unverified",
};

function GoogleMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true" focusable="false">
      <path
        fill="#4285f4"
        d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.92c1.7-1.57 2.68-3.88 2.68-6.62Z"
      />
      <path
        fill="#34a853"
        d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.92-2.26c-.8.54-1.84.86-3.04.86-2.34 0-4.32-1.58-5.03-3.7H.96v2.33A9 9 0 0 0 9 18Z"
      />
      <path fill="#fbbc05" d="M3.97 10.72a5.4 5.4 0 0 1 0-3.44V4.95H.96a9 9 0 0 0 0 8.1l3.01-2.33Z" />
      <path
        fill="#ea4335"
        d="M9 3.58c1.32 0 2.5.45 3.44 1.35l2.58-2.58A9 9 0 0 0 .96 4.95l3.01 2.33C4.68 5.16 6.66 3.58 9 3.58Z"
      />
    </svg>
  );
}

export function AuthPage({ mode, limits = [] }: { mode: "signIn" | "signUp"; limits?: AuthLimits }) {
  const t = useTranslations("auth");
  const locale = useLocale();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [status, setStatus] = useState<Status>("idle");
  const [google, setGoogle] = useState(false);
  // Tras entrar o confirmar el correo vuelve a donde estaba (p. ej. la página del pase, D-273); si no, a la cuenta.
  const [account, setAccount] = useState(`/${locale}/${locale === "en" ? "account" : "cuenta"}`);
  const [query, setQuery] = useState("");
  const emailRef = useRef<HTMLInputElement>(null);
  const signIn = mode === "signIn";
  const notice = NOTICES[status];
  const busy = status === "busy";
  useEarlyInput();

  useEffect(() => {
    void getConfig().then((c) => setGoogle(c.googleLogin));
    const raw = new URLSearchParams(window.location.search).get("volver");
    const back = safeReturn(raw?.split("?")[0], locale);
    if (new URLSearchParams(window.location.search).has("error")) setStatus("badLink");
    if (back && raw) {
      setAccount(raw.startsWith(back) ? raw : back);
      setQuery(`?volver=${encodeURIComponent(raw)}`);
    }
  }, [locale]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setStatus("busy");
    const res = signIn
      ? await authClient.signIn.email({ email, password, callbackURL: account })
      : await authClient.signUp.email({
          email,
          password,
          name: name.trim() || email.split("@")[0],
          callbackURL: account,
        });
    // La contraseña es correcta, pero falta confirmar el correo: el servidor acaba de enviar otro enlace (sendOnSignIn).
    if (res.error) setStatus(res.error.code === "EMAIL_NOT_VERIFIED" ? "unverified" : authErrorKey(res.error));
    else if (!signIn) setStatus("check");
    else router.push(account);
  };
  const magic = async () => {
    if (busy || !emailRef.current?.reportValidity()) return;
    setStatus("busy");
    const res = await authClient.signIn.magicLink({
      email,
      callbackURL: account,
      errorCallbackURL: `${window.location.pathname}${query}`,
    });
    setStatus(res.error ? authErrorKey(res.error) : "magic");
  };

  return (
    <div className="auth">
      <div className="auth-main">
        {!notice && (
          <>
            <header>
              <p className="eyebrow">{signIn ? t("signInEyebrow") : t("signUpEyebrow")}</p>
              <h1 className="auth-title">{signIn ? t("signInTitle") : t("signUpTitle")}</h1>
              <p className="auth-lead">{signIn ? t("signInLead") : t("signUpLead")}</p>
            </header>

            <form className="auth-form" onSubmit={(e) => void submit(e)}>
              {!signIn && (
                <div className="auth-field">
                  <label htmlFor="auth-name">
                    {t("name")} <span className="auth-optional">{t("optional")}</span>
                  </label>
                  <input
                    id="auth-name"
                    className="field"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    autoComplete="name"
                    maxLength={120}
                  />
                </div>
              )}
              <div className="auth-field">
                <label htmlFor="auth-email">{t("email")}</label>
                <input
                  id="auth-email"
                  ref={emailRef}
                  className="field"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  autoComplete="email"
                  placeholder={t("emailPlaceholder")}
                />
              </div>
              <PasswordField label={t("password")} value={password} onChange={setPassword} isNew={!signIn} />
              {signIn && (
                <p className="auth-forgot">
                  <Link href={`/${locale}/${locale === "en" ? "forgot-password" : "recuperar-contrasena"}`}>
                    {t("forgot")}
                  </Link>
                </p>
              )}
              <SubmitButton busy={busy}>{signIn ? t("submitSignIn") : t("submitSignUp")}</SubmitButton>
            </form>
          </>
        )}

        <div role="status" aria-live="polite">
          {(status === "badLink" || status === "error" || status === "tooMany" || status === "offline") && (
            <p className="auth-error">{t(status)}</p>
          )}
          {notice && <Notice title={t("sentTitle")} text={t(notice)} email={email} hint={t("sentHint")} />}
        </div>

        {notice ? (
          <button type="button" className="btn-secondary btn auth-again" onClick={() => setStatus("idle")}>
            {t("otherEmail")}
          </button>
        ) : (
          <>
            {(signIn || google) && (
              <div className="auth-alt">
                <p className="auth-or">
                  <span>{t("or")}</span>
                </p>
                {google && (
                  <button
                    type="button"
                    className="btn-secondary btn"
                    onClick={() => void authClient.signIn.social({ provider: "google", callbackURL: account })}
                  >
                    <GoogleMark />
                    {t("google")}
                  </button>
                )}
                {signIn && (
                  // Como el de enviar: sin deshabilitarlo, para que no pierda el foco mientras espera.
                  <button
                    type="button"
                    className="btn-secondary btn"
                    aria-disabled={busy || undefined}
                    onClick={() => void magic()}
                  >
                    <MailMark />
                    {t("magic")}
                  </button>
                )}
              </div>
            )}
            <p className="auth-switch">
              {signIn ? t("noAccount") : t("haveAccount")}{" "}
              <Link
                href={`/${locale}/${signIn ? (locale === "en" ? "sign-up" : "registro") : locale === "en" ? "sign-in" : "entrar"}${query}`}
              >
                {signIn ? t("submitSignUp") : t("submitSignIn")}
              </Link>
            </p>
          </>
        )}
      </div>

      {signIn ? (
        <AccountAside />
      ) : (
        <aside className="auth-aside">
          <h2 className="auth-aside-title">{t("asideSignUp")}</h2>
          <table className="auth-limits">
            <thead>
              <tr>
                <th scope="col">
                  <span className="sr-only">{t("limit")}</span>
                </th>
                <th scope="col">{t("without")}</th>
                <th scope="col">{t("with")}</th>
              </tr>
            </thead>
            <tbody>
              {limits.map((row) => (
                <tr key={row.key}>
                  <th scope="row">{t(`limits.${row.key}`)}</th>
                  <td>{row.anon}</td>
                  <td>{row.free}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="auth-aside-note">{t("noteSignUp")}</p>
        </aside>
      )}
    </div>
  );
}
