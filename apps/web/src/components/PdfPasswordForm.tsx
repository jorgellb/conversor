"use client";

// Contraseña de un PDF que una vista propia abre en el navegador (montar-pdf, copiar-de-pdf, marcadores-pdf), como en la
// plantilla común (D-17, D-326): la etiqueta dice siempre de qué archivo es y la contraseña solo vive en la memoria de la
// vista, sin guardarse ni subirse (D-330).
import { useTranslations } from "next-intl";
import { useId, useState } from "react";

import { PasswordInput } from "@/components/PasswordInput";
import type { ErrorParts } from "@/lib/error-text";

/** El archivo que pide contraseña y si la escrita no valía; `null` si el error es otro. */
export function lockedPdf(error: ErrorParts | null | undefined): { name: string; wrong: boolean } | null {
  if (!error?.detail || (error.code !== "PASSWORD_REQUIRED" && error.code !== "WRONG_PASSWORD")) return null;
  return { name: error.detail, wrong: error.code === "WRONG_PASSWORD" };
}

export function PdfPasswordForm({
  name,
  wrong,
  submitLabel,
  onSubmit,
  cancelLabel,
  onCancel,
}: {
  name: string;
  wrong: boolean;
  submitLabel: string;
  onSubmit: (password: string) => void;
  cancelLabel?: string;
  onCancel?: () => void;
}) {
  const t = useTranslations("tool");
  const te = useTranslations("errors");
  const id = useId();
  const [value, setValue] = useState("");
  return (
    <form
      className="card flex flex-wrap items-end gap-2 p-4"
      data-pdf-password={name}
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(value);
        setValue("");
      }}
    >
      <p role="alert" className="w-full text-sm">
        {wrong ? te("WRONG_PASSWORD") : te("PASSWORD_REQUIRED")}
      </p>
      <div className="flex flex-1 flex-col gap-1">
        <label htmlFor={id} className="text-sm font-medium">
          {t("passwordFor", { name })}
        </label>
        {/* El cuadro sale al pedir la contraseña: se escribe en él directamente. */}
        <PasswordInput
          id={id}
          show={t("showPassword")}
          hide={t("hidePassword")}
          // oxlint-disable-next-line jsx-a11y/no-autofocus
          autoFocus
          aria-invalid={wrong || undefined}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
      </div>
      <button className="btn" type="submit">
        {submitLabel}
      </button>
      {onCancel && cancelLabel && (
        <button className="btn-secondary btn" type="button" onClick={onCancel}>
          {cancelLabel}
        </button>
      )}
    </form>
  );
}
