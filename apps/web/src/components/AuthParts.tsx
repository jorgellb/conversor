"use client";

// Piezas comunes de entrar, crear cuenta y recuperar la contraseña (D-276, D-277).
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { useHydrated } from "@/lib/early-input";

/** El mismo mínimo que exige Better Auth (lib/auth.ts). */
export const MIN_PASSWORD = 10;

/** Error de Better Auth → texto: demasiados intentos, sin conexión o datos que no valen. */
export function authErrorKey(error: { status?: number; code?: string }): "tooMany" | "offline" | "error" {
  if (error.status === 429) return "tooMany";
  if (!error.status || error.status >= 500) return "offline";
  return "error";
}

export function MailMark() {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <rect x="3.5" y="5.5" width="17" height="13" rx="2" />
      <path d="m4 7.5 8 6 8-6" />
    </svg>
  );
}

function EyeMark({ off }: { off: boolean }) {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" />
      <circle cx="12" cy="12" r="2.8" />
      {off && <path d="m4 4 16 16" />}
    </svg>
  );
}

export function PasswordField({
  label,
  value,
  onChange,
  isNew,
  id = "auth-password",
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  isNew: boolean;
  id?: string;
}) {
  const t = useTranslations("auth");
  const [visible, setVisible] = useState(false);
  const filled = Math.min(value.length, MIN_PASSWORD);
  const toggle = visible ? t("hidePassword") : t("showPassword");
  return (
    <div className="auth-field">
      <label htmlFor={id}>{label}</label>
      <div className="auth-password">
        <input
          id={id}
          className="field"
          type={visible ? "text" : "password"}
          required
          minLength={isNew ? MIN_PASSWORD : undefined}
          maxLength={128}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          autoComplete={isNew ? "new-password" : "current-password"}
          autoCapitalize="none"
          spellCheck={false}
          aria-describedby={isNew ? `${id}-pista` : undefined}
        />
        <button
          type="button"
          className="auth-eye"
          onClick={() => setVisible((v) => !v)}
          aria-controls={id}
          aria-label={toggle}
          title={toggle}
        >
          <EyeMark off={visible} />
        </button>
      </div>
      {isNew && (
        <div className="auth-meter" data-ok={filled === MIN_PASSWORD}>
          <span className="auth-meter-bar" aria-hidden="true">
            <span style={{ transform: `scaleX(${filled / MIN_PASSWORD})` }} />
          </span>
          <span id={`${id}-pista`}>{t("passwordHint")}</span>
        </div>
      )}
    </div>
  );
}

export function SubmitButton({ busy, children }: { busy: boolean; children: React.ReactNode }) {
  // Sin JavaScript todavía, enviar el formulario solo recargaría la página y borraría lo escrito (D-283).
  const ready = useHydrated();
  // Mientras espera no se deshabilita: un botón deshabilitado pierde el foco y, si el servidor respondía con un error, el
  // foco se quedaba en el cuerpo de la página. Con aria-disabled sigue enfocado y el clic (o Enter) no vuelve a enviar.
  return (
    <button
      className="btn btn-lg auth-submit"
      type="submit"
      disabled={!ready}
      aria-disabled={busy || undefined}
      aria-busy={busy}
      data-waiting={!ready || undefined}
      onClick={(e) => {
        if (busy) e.preventDefault();
      }}
    >
      {busy && <span className="auth-spinner" aria-hidden="true" />}
      {children}
    </button>
  );
}

/** Aviso que sustituye al formulario: el foco pasa a su título para no perderse. */
export function Notice({ title, text, email, hint }: { title: string; text: string; email?: string; hint?: string }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <div className="auth-sent">
      <span className="auth-sent-mark">
        <MailMark />
      </span>
      <h1 ref={ref} tabIndex={-1} className="auth-title">
        {title}
      </h1>
      <p>{text}</p>
      {email && <p className="auth-sent-email">{email}</p>}
      {hint && <p className="muted">{hint}</p>}
    </div>
  );
}

/** Lo que hay dentro de la cuenta, para el lateral de entrar y de recuperar la contraseña. */
export function AccountAside() {
  const t = useTranslations("auth");
  return (
    <aside className="auth-aside">
      <h2 className="auth-aside-title">{t("asideSignIn")}</h2>
      <dl className="auth-items">
        {(["pass", "invoices", "usage", "history"] as const).map((key) => (
          <div key={key}>
            <dt>{t(`items.${key}.title`)}</dt>
            <dd>{t(`items.${key}.text`)}</dd>
          </div>
        ))}
      </dl>
      <p className="auth-aside-note">{t("noteSignIn")}</p>
    </aside>
  );
}
