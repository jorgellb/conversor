"use client";

import { useTranslations } from "next-intl";
import { useId, useState, type Ref } from "react";

/**
 * Campo para elegir un archivo dentro de un formulario (logotipo, certificado, membrete…). El `<input type="file">` a la
 * vista escribía «Choose File / No file chosen» en el idioma del navegador y no en el de la página, con otro aspecto que
 * el resto de botones: ahora es un botón de la web con el nombre del archivo elegido al lado. El nombre accesible es la
 * etiqueta más el texto del botón, y el archivo elegido va como descripción.
 */
export function FileField({
  label,
  accept,
  onFile,
  disabled,
  inputRef,
  file,
  className,
  labelClassName = "text-sm",
}: {
  label: string;
  accept: string;
  /** Se llama con el archivo elegido, o con null si se cancela la elección. */
  onFile: (file: File | null) => void | Promise<void>;
  disabled?: boolean;
  inputRef?: Ref<HTMLInputElement>;
  /** El archivo que la vista tiene ahora; si no se pasa, se enseña el último elegido. */
  file?: File | null;
  className?: string;
  labelClassName?: string;
}) {
  const t = useTranslations("tool");
  const id = useId();
  const [picked, setPicked] = useState<string | null>(null);
  const name = file === undefined ? picked : (file?.name ?? null);
  return (
    <div className={`file-field ${className ?? ""}`}>
      <span id={`${id}-l`} className={labelClassName}>
        {label}
      </span>
      <span className="file-field-row">
        <label className="btn-secondary btn btn-sm cursor-pointer" data-disabled={disabled || undefined}>
          <span id={`${id}-b`}>{t("chooseFile")}</span>
          <input
            ref={inputRef}
            type="file"
            className="sr-only"
            accept={accept}
            disabled={disabled}
            aria-labelledby={`${id}-l ${id}-b`}
            aria-describedby={`${id}-n`}
            onChange={(e) => {
              const chosen = e.target.files?.[0] ?? null;
              setPicked(chosen?.name ?? null);
              void onFile(chosen);
            }}
          />
        </label>
        <span id={`${id}-n`} className="file-field-name muted text-sm" title={name ?? undefined}>
          {name ?? t("noFileChosen")}
        </span>
      </span>
    </div>
  );
}
