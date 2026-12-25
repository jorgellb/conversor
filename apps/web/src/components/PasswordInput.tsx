"use client";

// Campo de contraseña con el botón que la enseña: el de la cuenta (D-276) y, desde D-469, el de las herramientas. Al ponerle
// contraseña a un documento, una errata que no se ve lo deja cerrado para siempre. Los textos los da quien lo usa: la cuenta
// y las herramientas los leen de apartados distintos (D-352).
import { useState, type ComponentProps } from "react";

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

export function PasswordInput({
  show,
  hide,
  ...input
}: { id: string; show: string; hide: string } & Omit<ComponentProps<"input">, "type" | "className">) {
  const [visible, setVisible] = useState(false);
  const toggle = visible ? hide : show;
  return (
    <div className="auth-password">
      <input
        autoComplete="off"
        autoCapitalize="none"
        spellCheck={false}
        {...input}
        className="field"
        type={visible ? "text" : "password"}
      />
      <button
        type="button"
        className="auth-eye"
        onClick={() => setVisible((v) => !v)}
        aria-controls={input.id}
        aria-label={toggle}
        title={toggle}
      >
        <EyeMark off={visible} />
      </button>
    </div>
  );
}
