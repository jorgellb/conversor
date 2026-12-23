"use client";

// Lo que va dentro del recuadro de una vista previa cuando no hay nada que enseñar: mientras llega, o en su lugar si el
// PDF tiene contraseña o el archivo no se deja abrir. Va con la página, y no con el código de la vista previa: así también
// está si ese código no llega (D-287).
import { useTranslations } from "next-intl";

/** Una hoja con candado (con contraseña) o con el formato del archivo. */
export function PreviewSheet({ name, locked }: { name?: string; locked?: boolean }) {
  return (
    <span className="preview-sheet" aria-hidden="true">
      {locked ? (
        <svg viewBox="0 0 20 20" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.4">
          <path
            d="M6.5 9V6.5a3.5 3.5 0 0 1 7 0V9M5 9h10v7.5H5zM10 12v1.75"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      ) : (
        name?.split(".").pop()?.toUpperCase()
      )}
    </span>
  );
}

export function PreviewNote({ reason, name }: { reason: "locked" | "unreadable" | "unplayable"; name: string }) {
  const t = useTranslations("result");
  return (
    <>
      {reason !== "unplayable" && <PreviewSheet name={name} locked={reason === "locked"} />}
      <figcaption className="muted text-sm">
        {t(reason === "locked" ? "previewLocked" : reason === "unplayable" ? "previewUnplayable" : "previewUnreadable")}
      </figcaption>
    </>
  );
}

/** Solo se lee si tarda: casi siempre la vista previa llega antes. */
export function PreviewWait() {
  const t = useTranslations("result");
  return <p className="preview-wait muted text-sm">{t("previewWait")}</p>;
}
