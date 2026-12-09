"use client";

import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import Link from "@/components/Link";
import { RELOADED_KEY, isStaleBuild, mayAutoReload } from "@/lib/stale-build";

/**
 * Algo ha reventado al pintar la página (D-287): la cabecera y el pie siguen, y se puede volver a intentar. Si es que la
 * página abierta es de la versión anterior de la web, se recarga sola una vez (D-305); si no, se dice qué hacer, con
 * salida al inicio y, cuando el servidor da un código del error, ese código para contárnoslo.
 */
export default function LocaleError({ error }: { error: Error & { digest?: string } }) {
  const t = useTranslations("errorPage");
  const locale = useLocale();
  const stale = isStaleBuild(error);
  const [reloading, setReloading] = useState(false);
  useEffect(() => {
    console.error(error);
    if (!isStaleBuild(error)) return;
    try {
      if (!mayAutoReload(sessionStorage.getItem(RELOADED_KEY), Date.now())) return;
      sessionStorage.setItem(RELOADED_KEY, String(Date.now()));
    } catch {
      return; // Sin almacenamiento no se sabe si ya se recargó: mejor enseñar el botón que arriesgar un bucle.
    }
    setReloading(true);
    window.location.reload();
  }, [error]);

  if (reloading) {
    return (
      <p className="muted mx-auto max-w-2xl px-4 py-16 text-center" role="status">
        {t("updating")}
      </p>
    );
  }
  // Sin `lib/site`, que trae el catálogo entero: esta página tiene que cargar aunque falle casi todo.
  const contact = `/${locale}/${locale === "en" ? "contact" : "contacto"}`;
  return (
    <div className="mx-auto max-w-2xl px-4 py-16 text-center" role="alert" data-error-page={stale ? "stale" : "error"}>
      <h1 className="text-4xl font-extrabold">{t(stale ? "staleTitle" : "title")}</h1>
      <p className="muted mt-3">{t(stale ? "staleText" : "text")}</p>
      <div className="mt-6 flex flex-wrap justify-center gap-2">
        {/* Recarga completa: tras un despliegue, el código que falta es el de la versión anterior. */}
        <button type="button" className="btn" onClick={() => window.location.reload()}>
          {t("reload")}
        </button>
        <Link className="btn-secondary btn" href={`/${locale}`}>
          {t("home")}
        </Link>
      </div>
      <p className="muted mt-8 text-sm">
        {t.rich(error.digest ? "reportCode" : "report", {
          code: error.digest ?? "",
          contact: (chunks) => (
            <Link href={contact} className="underline">
              {chunks}
            </Link>
          ),
          mono: (chunks) => <code className="select-all">{chunks}</code>,
        })}
      </p>
    </div>
  );
}
