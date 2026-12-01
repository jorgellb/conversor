"use client";

import { useTranslations } from "next-intl";
import { useEffect } from "react";

/** Algo ha reventado al pintar la página (D-287): la cabecera y el pie siguen, y se puede volver a intentar. */
export default function LocaleError({ error }: { error: Error & { digest?: string } }) {
  const t = useTranslations("errorPage");
  useEffect(() => console.error(error), [error]);
  return (
    <div className="mx-auto max-w-2xl px-4 py-16 text-center" role="alert">
      <h1 className="text-4xl font-extrabold">{t("title")}</h1>
      <p className="muted mt-3">{t("text")}</p>
      {/* Recarga completa: tras un despliegue, el código que falta es el de la versión anterior. */}
      <button type="button" className="btn mt-6" onClick={() => window.location.reload()}>{t("reload")}</button>
    </div>
  );
}
