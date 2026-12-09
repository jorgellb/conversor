"use client";

import { detectFile, extOfName } from "@conversor/client-tools/filetype";
import { useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { routeKind } from "@/lib/conversions";
import { handOff } from "@/lib/handoff";
import { PageHero } from "./art/MiniScene";
import { FileSources } from "./extras/FileSources";

/** conversor-pdf (7.22): detecta el tipo por los bytes (como convertir-archivo) y ofrece solo las conversiones posibles. */
export function ConverterPage({
  tools,
}: {
  tools: { name: string; href: string; inputs: string[]; outputs: string[] }[];
}) {
  const t = useTranslations("converter");
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [ext, setExt] = useState("");

  async function choose(next: File | null) {
    if (!next) {
      setFile(null);
      setExt("");
      return;
    }
    const declared = extOfName(next.name);
    const detected = await detectFile(next).catch(() => null);
    // Archivo y tipo a la vez: antes el archivo nuevo salía un momento con las conversiones del anterior.
    setFile(next);
    // Sin tipo reconocible (o un contenedor ambiguo), la extensión, como hasta ahora.
    setExt(detected ? routeKind(detected.ext, declared) : declared);
  }
  const options = file
    ? tools.filter((tool) => tool.inputs.includes(ext) && (ext === "pdf" || tool.outputs.includes("pdf")))
    : [];
  return (
    <div className="flex flex-col gap-4">
      <PageHero kind="convert" title={t("title")} intro={t("intro")}>
        <div className="mt-5 flex flex-col items-start gap-3">
          <label className="btn cursor-pointer px-6 py-3 text-base">
            {t("choose")}
            <input
              type="file"
              className="sr-only"
              onChange={(e) => {
                // Sin vaciarlo, volver a elegir el mismo archivo no hacía nada.
                void choose(e.target.files?.[0] ?? null);
                e.target.value = "";
              }}
            />
          </label>
          <FileSources accept={[]} multiple={false} align="start" onFiles={(list) => void choose(list[0])} />
        </div>
      </PageHero>
      {/* El nombre y si hay conversión se anuncian desde una zona que ya estaba; los botones, fuera de ella. */}
      <div role="status">
        {file && (
          <>
            <p className="font-medium">{file.name}</p>
            <p className="mt-2">{options.length ? t("options") : t("none")}</p>
          </>
        )}
      </div>
      {file && options.length > 0 && (
        <ul className="mt-2 flex flex-wrap gap-2">
          {options.map((tool) => (
            <li key={tool.href}>
              <button
                type="button"
                className="btn-secondary btn"
                onClick={() => {
                  handOff([file]);
                  router.push(tool.href);
                }}
              >
                {tool.name}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
