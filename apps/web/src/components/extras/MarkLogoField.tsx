"use client";

// marca-de-agua-imagen (D-456): el logo se elige aparte de las fotos, para que no haya duda de cuál es.
import { useTranslations } from "next-intl";

import { FileField } from "../FileField";

export function MarkLogoField({ file, onFile }: { file: File | null; onFile: (file: File | null) => void }) {
  const t = useTranslations("markImage");
  return (
    <div className="mt-4 flex flex-col gap-1">
      {/* Cancelar la elección no quita el que ya estaba. */}
      <FileField
        label={t("logo")}
        accept=".png,.jpg,.jpeg,.webp"
        file={file}
        onFile={(chosen) => {
          if (chosen) onFile(chosen);
        }}
      />
      <p className="muted text-sm">{t("hint")}</p>
    </div>
  );
}
