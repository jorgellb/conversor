"use client";
// render-modelo-3d (7.20, F7-H, D-257): una imagen PNG de cada modelo con three.js en el navegador. Un único
// renderizador fuera de pantalla (con alfa para el fondo transparente) del tamaño pedido; el modelo se encuadra desde el
// ángulo elegido. WebGL en un OffscreenCanvas dentro de un worker no sirve aquí: el 3MF y el AMF necesitan DOMParser.
// three.js no viaja con la página: va en `render-model.ts`, que se pide al elegir los modelos (o al acercarse a los
// botones) y, como tarde, al pulsar «Renderizar».
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { recordUse, rememberedOptions, rememberOptions } from "@/lib/prefs";
import type { ClientSpec } from "@/lib/registry";

import { OptionsForm, defaultsOf } from "../OptionsForm";
import { isModel, ModelError } from "./model-files";
import type { RenderOptions } from "./render-model";

type Values = Record<string, unknown>;
interface Rendered {
  name: string;
  url: string;
  bytes: Uint8Array;
}

type RenderLib = typeof import("./render-model");
let renderLib: Promise<RenderLib> | null = null;

/** El trozo con three.js, una sola vez; un fallo de red no se queda guardado y el siguiente intento lo vuelve a pedir. */
function loadRenderer(): Promise<RenderLib> {
  renderLib ??= import("./render-model").catch((err: unknown) => {
    renderLib = null;
    throw err;
  });
  return renderLib;
}

const warmUp = () => void loadRenderer().catch(() => undefined);

export function RenderModelView({ spec }: { spec: ClientSpec }) {
  const t = useTranslations("visor3d");
  const tt = useTranslations("tool");
  const te = useTranslations("errors");
  const locale = useLocale() as "es" | "en";
  const properties = spec.schema.properties;
  const [values, setValues] = useState<Values>(() => defaultsOf(properties));
  const [files, setFiles] = useState<File[]>([]);
  const [results, setResults] = useState<Rendered[]>([]);
  const [zip, setZip] = useState<string | null>(null);
  const [running, setRunning] = useState<number | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [status, setStatus] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const saved = rememberedOptions(spec.slug);
    if (Object.keys(saved).length) setValues((v) => ({ ...v, ...saved }));
  }, [spec.slug]);

  useEffect(
    () => () => {
      results.forEach((r) => URL.revokeObjectURL(r.url));
      if (zip) URL.revokeObjectURL(zip);
    },
    [results, zip],
  );

  const models = files.filter((f) => isModel(f.name));

  async function run() {
    if (!models.length) return;
    rememberOptions(spec.slug, values, spec.secretFields);
    const o = values as unknown as RenderOptions;
    setRunning(0);
    setErrors([]);
    let lib: RenderLib;
    try {
      lib = await loadRenderer();
    } catch {
      setErrors([te("NETWORK")]);
      setRunning(null);
      return;
    }
    const { loadModel, overrideColor, placeOnFloor, renderToPng, zipSync } = lib;
    const done: Rendered[] = [];
    const failed: string[] = [];
    for (const [i, main] of models.entries()) {
      setRunning(i / models.length);
      try {
        const loaded = await loadModel(
          main,
          files.filter((f) => f !== main),
          { missing: (name) => t("missing", { name }), ktx2: t("ktx2") },
          o.eje_vertical,
        );
        try {
          placeOnFloor(loaded.root);
          if (o.color_modelo === "propio") overrideColor(loaded.root, o.color);
          const bytes = await renderToPng(loaded.root, o);
          done.push({
            name: `${main.name.replace(/\.[^.]+$/, "")}.png`,
            bytes,
            url: URL.createObjectURL(new Blob([new Uint8Array(bytes)], { type: "image/png" })),
          });
        } finally {
          loaded.dispose();
        }
      } catch (err) {
        if (err instanceof ModelError && err.code === "NO_WEBGL") {
          failed.push(t("noWebgl"));
          break;
        }
        failed.push(
          `${main.name}: ${err instanceof ModelError && err.code === "MISSING" ? t("error.MISSING", { names: err.message }) : t(`error.${err instanceof ModelError ? err.code : "CORRUPT_FILE"}`)}`,
        );
      }
    }
    setResults(done);
    setErrors(failed);
    if (done.length > 1) {
      const used = new Set<string>();
      const tree: Record<string, [Uint8Array, { level: 0 }]> = {};
      for (const r of done) {
        let name = r.name;
        for (let n = 2; used.has(name); n++) name = r.name.replace(/\.png$/, `-${n}.png`);
        used.add(name);
        tree[name] = [r.bytes, { level: 0 }];
      }
      setZip(URL.createObjectURL(new Blob([new Uint8Array(zipSync(tree))], { type: "application/zip" })));
    } else setZip(null);
    setRunning(null);
    setStatus(t("rendered", { n: done.length }));
    if (done.length) recordUse(spec.slug);
  }

  const background =
    values.fondo === "transparente"
      ? "repeating-conic-gradient(#e5e7eb 0 25%, #fff 0 50%) 50% / 16px 16px"
      : values.fondo === "blanco"
        ? "#fff"
        : String(values.color_fondo);
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="flex flex-col gap-4">
        <div
          className="card flex flex-col gap-3 p-4"
          onDragEnter={warmUp}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            setFiles(Array.from(e.dataTransfer.files).slice(0, spec.maxFiles ?? 20));
          }}
        >
          <button
            type="button"
            className="btn"
            onClick={() => fileRef.current?.click()}
            onPointerEnter={warmUp}
            onFocus={warmUp}
            data-render-open
          >
            {t("openModels")}
          </button>
          <input
            ref={fileRef}
            type="file"
            multiple
            className="sr-only"
            aria-label={t("openModels")}
            data-render-input
            accept=".stl,.obj,.mtl,.3mf,.ply,.glb,.gltf,.bin,.amf,.png,.jpg,.jpeg,.webp"
            onChange={(e) => {
              setFiles(Array.from(e.target.files ?? []).slice(0, spec.maxFiles ?? 20));
              e.target.value = "";
              warmUp();
            }}
          />
          <p className="muted text-sm">{models.length ? t("chosen", { n: models.length }) : t("formats")}</p>
        </div>
        <section aria-label={tt("options")}>
          <h2 className="mb-2 font-semibold">{tt("options")}</h2>
          <OptionsForm
            properties={properties}
            values={values}
            onChange={setValues}
            locale={locale}
            secretFields={spec.secretFields}
            moreLabel={t("moreOptions")}
          />
        </section>
        <button
          type="button"
          className="btn"
          disabled={!models.length || running !== null}
          onClick={() => void run()}
          onPointerEnter={warmUp}
          onFocus={warmUp}
          data-render-run
        >
          {running !== null ? t("rendering", { pct: Math.round(running * 100) }) : t("render")}
        </button>
        <p className="muted text-xs">{t("privacy")}</p>
      </div>
      <aside className="flex flex-col gap-4" aria-label={tt("result")}>
        <div aria-live="polite" className="sr-only">
          {status}
        </div>
        {errors.map((e) => (
          <p key={e} role="alert" className="card border-danger p-3 text-sm text-danger">
            {e}
          </p>
        ))}
        {results.length > 0 && (
          <section className="card flex flex-col gap-3 p-4">
            <h2 className="font-semibold">{tt("result")}</h2>
            {zip && (
              <a className="btn" href={zip} download="renders.zip" data-render-zip>
                {t("downloadAll")}
              </a>
            )}
            <ul className="grid grid-cols-2 gap-3">
              {results.map((r) => (
                <li key={r.url} className="flex flex-col gap-1">
                  <img
                    src={r.url}
                    alt={r.name}
                    className="aspect-square w-full rounded border object-contain"
                    style={{ background }}
                    data-render-image
                  />
                  <a className="text-sm underline" href={r.url} download={r.name}>
                    {t("download", { name: r.name })}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}
      </aside>
    </div>
  );
}
