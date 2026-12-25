"use client";

import { useLocale, useTranslations } from "next-intl";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { ApiError } from "@/lib/api-client";
import { billingConfig, needsPass, passState } from "@/lib/billing";
import { cancelBrowser, ClientToolError, prepareBrowser, runInBrowser } from "@/lib/client-runner";
import { errorText } from "@/lib/error-text";
import { useEarlyInput } from "@/lib/early-input";
import { handOff, takeHandOff } from "@/lib/handoff";
import { lockedOfficeFiles } from "@/lib/locked-office";
import { CLIENT_MAX_MB, runHybrid, runsInBrowser, serverCanTake } from "@/lib/hybrid";
import { acceptOf, extOf, formatSize, nameParts } from "@/lib/file-name";
import { existingToken, hasSession, identityToken } from "@/lib/identity";
import { isPageDefault } from "@/lib/option-defaults";
import { DRAWN } from "@/lib/own-options";
import { recordUse, rememberedOptions, rememberOptions } from "@/lib/prefs";
import type { ClientSpec } from "@/lib/registry";
import { applicationRole } from "@/lib/roles";
import { MAX_PREVIEWS, previewPlan, TEXT_PREVIEW_BYTES } from "@/lib/preview";
import { savingOf } from "@/lib/saving";
import {
  LIVE_IMAGE_PREVIEW,
  LIVE_PREVIEW,
  LIVE_PREVIEW_MAX_MB,
  liveImageMaxMb,
  liveInputs,
  tooBigForLive,
} from "@/lib/live-preview";
import { printPdf } from "@/lib/print";
import { saveData } from "@/lib/save-data";
import { optional } from "@/lib/lazy-load";
import { getConfig } from "@/lib/runtime";
import {
  finishJob,
  forgetJob,
  justReloaded,
  resumeServerJob,
  runServerJob,
  shouldResume,
  storedJob,
  type JobView,
  type Phase,
} from "@/lib/server-job";
import { useLeaveWarning, useTabStatus } from "@/lib/tab-status";

import dynamic from "next/dynamic";

import type { AiReady } from "./AiPanel";
import { CloudSave } from "./extras/CloudButtons";
import { FileSources } from "./extras/FileSources";
import { PreviewNote, PreviewWait } from "./extras/PreviewNote";
import { ResultActions } from "./extras/ResultActions";
import { FileList } from "./FileList";
import { defaultsOf, OptionsForm, visible } from "./OptionsForm";
import { PasswordInput } from "./PasswordInput";
import { solveTurnstile } from "./turnstile";

// Extras de unas pocas herramientas o que solo salen con el resultado: se cargan al mostrarse, no al abrir la página,
// para que la hidratación de ToolRunner no sea una tarea larga en móvil (Lighthouse, 1.3; D-190).
const AiPanel = dynamic(() => optional(() => import("./AiPanel").then((m) => m.AiPanel)), { loading: () => null });
const BookletPreview = dynamic(() => optional(() => import("./extras/BookletPreview").then((m) => m.BookletPreview)), {
  loading: () => null,
});
const CropPicker = dynamic(() => optional(() => import("./extras/CropPicker").then((m) => m.CropPicker)), {
  loading: () => null,
});
const ImageCropPicker = dynamic(
  () => optional(() => import("./extras/ImageCropPicker").then((m) => m.ImageCropPicker)),
  { loading: () => <div className="crop-image-wait" /> },
);
const ImageTurnPicker = dynamic(
  () => optional(() => import("./extras/ImageTurnPicker").then((m) => m.ImageTurnPicker)),
  { loading: () => <div className="crop-image-wait" /> },
);
const ImageSplitPreview = dynamic(
  () => optional(() => import("./extras/ImageSplitPreview").then((m) => m.ImageSplitPreview)),
  { loading: () => <div className="crop-image-wait" /> },
);
const MarkLogoField = dynamic(() => optional(() => import("./extras/MarkLogoField").then((m) => m.MarkLogoField)));
const ImageZonesPicker = dynamic(
  () => optional(() => import("./extras/ImageZonesPicker").then((m) => m.ImageZonesPicker)),
  { loading: () => <div className="crop-image-wait" /> },
);
// Su línea está desde el principio y con el mismo alto que tendrá (`min-h-6` en MailShare): con varios archivos, empujaba las
// filas de debajo.
const MailShare = dynamic(() => optional(() => import("./extras/MailShare").then((m) => m.MailShare)), {
  loading: () => <div className="h-6 w-full" />,
});
const LinkShare = dynamic(() => optional(() => import("./extras/LinkShare").then((m) => m.LinkShare)), {
  loading: () => null,
});
const MetadataPanel = dynamic(() => optional(() => import("./extras/MetadataPanel").then((m) => m.MetadataPanel)), {
  loading: () => null,
});
// Oferta del pase (D-273): solo cuando una herramienta avanzada lo pide.
const PassOffer = dynamic(() => optional(() => import("./billing/PassOffer").then((m) => m.PassOffer)), {
  loading: () => null,
});
const PrintExtras = dynamic(() => optional(() => import("./extras/PrintExtras").then((m) => m.PrintExtras)), {
  loading: () => null,
});
// Vista previa del resultado (D-314): solo al terminar, dentro de un recuadro que ya está puesto.
const ResultPreview = dynamic(
  () =>
    optional(
      () => import("./extras/ResultPreview").then((m) => m.ResultPreview),
      ({ file }) => <PreviewNote reason="unreadable" name={file.name} />,
    ),
  { loading: () => <PreviewWait /> },
);
// Vista previa en vivo de las opciones (D-318): solo en sus herramientas y con un PDF elegido.
// Las dos, mientras llega su código, con un recuadro vacío del mismo alto: aparecer después empujaba «Empezar» hacia abajo
// justo cuando se iba a pulsar, y el clic se perdía si el botón se movía entre pulsar y soltar.
const LivePreview = dynamic(() => optional(() => import("./extras/LivePreview").then((m) => m.LivePreview)), {
  loading: () => (
    <figure className="live-preview" aria-hidden="true">
      <figcaption>
        <span className="font-semibold">{" "}</span>
        <span className="muted text-sm">{" "}</span>
      </figcaption>
      <div className="live-preview-frame" />
      <div className="live-preview-nav-slot" />
    </figure>
  ),
});
const LiveImagePreview = dynamic(
  () => optional(() => import("./extras/LiveImagePreview").then((m) => m.LiveImagePreview)),
  {
    loading: () => (
      <figure className="live-image" aria-hidden="true">
        <figcaption>
          <span className="font-semibold">{" "}</span>
          <span className="muted text-sm">{" "}</span>
        </figcaption>
        <div className="live-image-compare" data-empty="" />
        <div className="live-image-stats" />
      </figure>
    ),
  },
);

interface ResultFile {
  name: string;
  url: string;
  size: number;
  mime: string;
  note?: string | null;
  local: boolean;
  /** Posición en las salidas del trabajo de servidor (para enviarla por correo). */
  position?: number;
}

type State =
  | { kind: "idle" }
  | { kind: "running"; phase: Phase | { kind: "local"; progress: number } }
  | {
      kind: "done";
      files: ResultFile[];
      notes: string[];
      display?: string[];
      inputs: { name: string; size: number }[];
      expiresAt?: string | null;
      jobId?: string;
      /** Los PDF salen con contraseña (proteger-pdf): no hay nada que enseñar de ellos. */
      locked?: boolean;
    }
  | {
      kind: "error";
      code: string;
      message?: string;
      detail?: string;
      server?: boolean;
      serverHint?: boolean;
      /** Los DOCX, XLSX y PPTX con contraseña de apertura que se han enviado (D-480). */
      lockedOffice?: File[];
      /** El pase amplía el límite que ha parado la tarea (D-300, D-426). */
      pass?: boolean;
    };

export interface NextTool {
  slug: string;
  name: string;
  href: string;
  inputs: string[];
}

/** «Seguir con otra herramienta» enseña primero estas (las relacionadas van delante); el resto, al pedirlo. */
const FOLLOW_UPS_SHOWN = 12;

/** «Archivo dañado» que reparar-pdf no arregla: uno vacío o una imagen que no se puede leer (client-tools, inputs.ts). */
const UNREPAIRABLE = /^(file_empty|file_damaged):/;

/** El ZIP con todos los archivos: las herramientas lo añaden al final cuando hay más de uno. Otro .zip es un resultado más. */
function zipOfAll<T extends { name: string }>(files: T[]): T | undefined {
  const last = files.at(-1);
  return files.length > 1 && last?.name.endsWith(".zip") ? last : undefined;
}

/** «Descargar todo», lo primero (D-463): en el móvil quedaba debajo de todas las vistas previas. */
function allFirst<T extends { name: string }>(files: T[]): T[] {
  const all = zipOfAll(files);
  return all ? [all, ...files.filter((f) => f !== all)] : files;
}

/** Tarea terminada del servidor → lo que enseña la página. */
function stateOf(job: JobView, inputs: { name: string; size: number }[]): State {
  if (job.status !== "succeeded")
    return {
      kind: "error",
      code: job.error?.code ?? "INTERNAL",
      message: job.error?.message,
      server: true,
      pass: job.error?.pass,
    };
  const files = job.outputs.map((o, position) => ({
    name: o.name,
    size: o.size,
    mime: o.mime,
    note: o.note,
    url: o.url,
    local: false,
    position,
  }));
  return { kind: "done", files, notes: [], inputs, expiresAt: job.expires_at, jobId: job.id };
}

export function ToolRunner({
  spec,
  retentionHours,
  nextTools,
  enabled,
  pdfaHref,
  fixTools,
  preset,
}: {
  spec: ClientSpec;
  retentionHours: number;
  nextTools: NextTool[];
  enabled: boolean;
  /** validar-pdfa: «Convertir a PDF/A» lleva los mismos archivos a pdf-a-pdfa (A.6). */
  pdfaHref?: string;
  /** Herramientas que arreglan un PDF que no ha podido procesarse (D-300): reparar-pdf y desbloquear-pdf. */
  fixTools?: { repair?: string; unlock?: string; unlockOffice?: string };
  /** convertir-archivo (7.22): opciones fijadas por la conversión elegida (p. ej., el formato); no se muestran ni se recuerdan. */
  preset?: Record<string, string>;
}) {
  const t = useTranslations("tool");
  const te = useTranslations("errors");
  const tr = useTranslations("result");
  const tp = useTranslations("password");
  const locale = useLocale() as "es" | "en";
  const router = useRouter();
  const properties = spec.schema.properties;
  /** Los tramos de cada archivo se escriben a su lado cuando la opción es una lista (unir-pdf). En dividir-word es un texto más. */
  const rangesByFile = properties.rangos?.type === "array";
  const [files, setFiles] = useState<File[]>([]);
  /** El logo de marca-de-agua-imagen: va con las fotos, y la opción «logo» dice cuál es. */
  const [logo, setLogo] = useState<File | null>(null);
  const filesRef = useRef<File[]>([]);
  filesRef.current = files;
  // Rangos de unir-pdf, con su archivo: al reordenar o quitar, cada uno sigue con el suyo (D-277).
  const [ranges, setRanges] = useState<Map<File, string>>(new Map());
  const [fileNote, setFileNote] = useState("");
  const [values, setValues] = useState<Record<string, unknown>>(() => defaultsOf(properties, locale));
  const [state, setState] = useState<State>({ kind: "idle" });
  // Contraseñas de PDF escritas por el usuario: solo en memoria y solo para las herramientas de navegador (D-17).
  const [passwords, setPasswords] = useState<Record<string, string>>({});
  const [askPassword, setAskPassword] = useState<{ name: string; wrong: boolean } | null>(null);
  const [passwordValue, setPasswordValue] = useState("");
  const [dragging, setDragging] = useState(false);
  const [allFollowUps, setAllFollowUps] = useState(false);
  const firstMoreRef = useRef<HTMLButtonElement>(null);
  // Valor copiado (contraseña generada, código leído…) o que no se ha podido copiar; vuelve a «Copiar» pasados 4 s.
  const [copied, setCopied] = useState<{ index: number; ok: boolean } | null>(null);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(null), 4000);
    return () => clearTimeout(timer);
  }, [copied]);
  const turnstileBox = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  // Cada ejecución tiene su número: lo que llegue de una cancelada o anterior no toca la página.
  const runRef = useRef(0);
  const resultRef = useRef<HTMLHeadingElement>(null);
  const chooserRef = useRef<HTMLInputElement>(null);
  const startRef = useRef<HTMLButtonElement>(null);
  const remedyRef = useRef<HTMLButtonElement>(null);
  // A dónde va el foco cuando desaparece el botón que se ha pulsado (quitar el último archivo, cancelar, empezar de
  // nuevo): sin esto se quedaba en el <body> y con el teclado había que volver a recorrer la página desde arriba.
  const focusNext = useRef<"chooser" | "start" | null>(null);
  const noFiles = spec.inputs.length === 0;
  // Herramientas de IA (6.6): cuenta, modelo disponible, peticiones y consentimiento antes de poder empezar. Si la IA es
  // una opción (imagen-a-excel, D-161) y está apagada, la herramienta funciona como cualquier otra.
  const isAi = spec.costClass === "ai" && (!spec.aiOption || values[spec.aiOption] !== false);
  const [ai, setAi] = useState<AiReady>({ ready: false });
  const onAiChange = useCallback((next: AiReady) => setAi((cur) => (cur.ready === next.ready ? cur : next)), []);
  const aiRefresh = state.kind === "done" || state.kind === "error" ? 1 : 0;
  // Opciones obligatorias sin valor (la URL de web-a-pdf): no se puede empezar.
  const missingRequired = (spec.schema.required ?? []).some((k) => {
    const v = values[k];
    return v === undefined || v === null || (typeof v === "string" && !v.trim());
  });
  const accept = acceptOf(spec.inputs);

  useEarlyInput();
  const presetKey = JSON.stringify(preset ?? {});
  useEffect(() => {
    // Lo que ya se haya cambiado a mano mientras cargaba la página manda sobre las opciones recordadas.
    setValues((v) => {
      const remembered = Object.entries(rememberedOptions(spec.slug)).filter(([k, value]) => {
        const p = properties[k];
        // Una opción quitada o un valor que ya no existe haría fallar la tarea.
        return p && (!p.enum || p.enum.includes(value as never)) && isPageDefault(p, v[k], locale);
      });
      return { ...v, ...Object.fromEntries(remembered), ...JSON.parse(presetKey) };
    });
    const incoming = takeHandOff();
    if (incoming.length) setFiles(incoming);
    // `properties` sale de `spec` y cambia con `spec.slug`.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [spec.slug, presetKey]);

  // El recuadro o las zonas se dibujaron sobre otra foto.
  const drawnOn = useRef<File | null>(null);
  const [firstFile] = files;
  useEffect(() => {
    const drawn = DRAWN[spec.slug];
    if (!firstFile || !drawn) return;
    if (drawnOn.current && drawnOn.current !== firstFile) {
      const start = defaultsOf(properties, locale);
      setValues((v) => ({ ...v, ...Object.fromEntries(drawn.map((k) => [k, start[k]])) }));
    }
    drawnOn.current = firstFile;
    // `properties` sale de `spec` y cambia con `spec.slug`.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [firstFile, spec.slug, locale]);

  const addFiles = useCallback(
    (list: FileList | File[]) => {
      const all = Array.from(list);
      const accepted = all.filter((f) => spec.inputs.includes(extOf(f.name)));
      const rejected = all.filter((f) => !accepted.includes(f));
      const max = Math.max(1, spec.maxFiles || 20);
      const notes = rejected.length
        ? [
            t("rejectedType", {
              names: rejected.map((f) => f.name).join(", "),
              formats: spec.inputs.map((e) => e.toUpperCase()).join(", "),
            }),
          ]
        : [];
      if (accepted.length) {
        // Las que reciben un solo archivo lo cambian por el nuevo; antes se quedaba el primero sin decir nada.
        const next = max === 1 ? accepted.slice(0, 1) : [...filesRef.current, ...accepted];
        if (next.length > max || (max === 1 && accepted.length > 1)) notes.push(t("rejectedMax", { max }));
        setFiles(next.slice(0, max));
        if (spec.where !== "server") prepareBrowser();
        // Lo que hubiera en marcha o terminado era de los archivos anteriores.
        runRef.current += 1;
        abortRef.current?.abort();
        forgetJob(spec.slug);
        setState({ kind: "idle" });
      }
      setFileNote(notes.join(" "));
    },
    [spec.inputs, spec.maxFiles, spec.slug, spec.where, t],
  );

  /** El selector de archivos o, en las que no reciben archivos, el botón de empezar. */
  const focusChooser = () => {
    focusNext.current = noFiles ? "start" : "chooser";
  };

  const removeFile = (i: number) => {
    // Con el último archivo desaparece la lista: el foco vuelve a «Elegir archivos». Con más, lo lleva FileList.
    if (files.length === 1) focusChooser();
    setFiles(files.filter((_, j) => j !== i));
    setFileNote("");
    setState({ kind: "idle" });
  };

  const cleanOptions = useMemo(() => {
    const out: Record<string, unknown> = {};
    // Las opciones ocultas por «x-show-if» viajan con su valor por defecto.
    for (const [k, p] of Object.entries(properties)) out[k] = visible(p, values) ? values[k] : (p.default ?? null);
    if (rangesByFile) out.rangos = files.map((f) => ranges.get(f) ?? "");
    return out;
  }, [properties, rangesByFile, values, files, ranges]);

  const markLogo = spec.slug === "marca-de-agua-imagen" && values.tipo === "imagen" ? logo : null;

  function cancel() {
    runRef.current += 1;
    abortRef.current?.abort();
    cancelBrowser(spec.slug);
    forgetJob(spec.slug);
    focusNext.current = "start";
    setState({ kind: "idle" });
  }

  async function start(pw: Record<string, string> = passwords) {
    abortRef.current?.abort();
    const run = ++runRef.current;
    const show = (next: State) => {
      if (runRef.current === run) setState(next);
    };
    setAskPassword(null);
    // El aviso de un archivo que no valía era de antes: no se queda junto al resultado.
    setFileNote("");
    setCopied(null);
    setAllFollowUps(false);
    // Desde ya, antes de la primera espera: un doble clic no lanza dos tareas.
    show({ kind: "running", phase: { kind: "local", progress: 0 } });
    const controller = new AbortController();
    abortRef.current = controller;
    const inputs = files.map(({ name, size }) => ({ name, size }));
    rememberOptions(spec.slug, values, [...spec.secretFields, ...Object.keys(preset ?? {})]);
    try {
      // Las de navegador no necesitan al servidor para nada: funcionan sin conexión (8.3).
      const config = spec.where === "client" ? null : await getConfig().catch(() => null);
      // Sin red no hay configuración: las híbridas siguen en el navegador si el archivo cabe en el límite de serie (D-287).
      const local =
        spec.where === "client" ||
        (!noFiles && runsInBrowser(spec, files, config?.clientMaxMb ?? CLIENT_MAX_MB, cleanOptions));
      if (!config && !local) throw new ApiError("NETWORK", "", 0);
      // Si empieza en el navegador y no puede con el tamaño (memoria, píxeles), se repite en el servidor cuando este sí
      // puede (lib/hybrid.ts): antes se quedaba en el error del navegador aunque hubiera conexión.
      const outcome = await runHybrid({
        spec,
        inBrowser: !config || local,
        online: Boolean(config),
        browser: () =>
          runInBrowser(
            spec.slug,
            markLogo ? [...files, markLogo] : files,
            cleanOptions,
            (progress) => show({ kind: "running", phase: { kind: "local", progress } }),
            pw,
            locale,
          ),
        server: async () => {
          if (!config) throw new ApiError("NETWORK", "", 0);
          // Lo que se repite aquí tras fallar en el navegador no sigue si mientras tanto se ha cancelado.
          if (runRef.current !== run) throw new ClientToolError("CANCELLED", "");
          // Lo que usa mucho servidor pide el pase (D-273): se comprueba antes de subir nada.
          if (needsPass(spec, cleanOptions)) {
            const cfg = await billingConfig().catch(() => null);
            if (cfg?.required && !(await passState().catch(() => null))?.active) return null;
          }
          show({ kind: "running", phase: { kind: "upload", percent: 0 } });
          const token = await identityToken(async () => {
            if (!turnstileBox.current) throw new ApiError("TURNSTILE_FAILED", "", 403);
            return solveTurnstile(turnstileBox.current, config.turnstileSiteKey, locale);
          });
          const job = await runServerJob(
            spec.slug,
            files,
            cleanOptions,
            token,
            (phase) => show({ kind: "running", phase }),
            controller.signal,
            isAi ? { ai_consent: true } : undefined,
          );
          finishJob(spec.slug);
          return job;
        },
      });
      if (runRef.current !== run) return;
      if (outcome.where === "browser") {
        const result = outcome.result;
        const out = result.outputs.map((o) => ({
          name: o.name,
          size: o.bytes.length,
          mime: o.mime,
          note: o.note,
          local: true,
          url: URL.createObjectURL(new Blob([new Uint8Array(o.bytes)], { type: o.mime })),
        }));
        show({ kind: "done", files: out, notes: result.notes, display: result.display, inputs });
      } else {
        const job = outcome.result;
        if (!job) {
          show({ kind: "error", code: "PASS_REQUIRED" });
          return;
        }
        const result = stateOf(job, inputs);
        const next =
          result.kind === "done"
            ? { ...result, locked: Boolean(cleanOptions.contrasena_apertura) }
            : result.kind === "error" && result.code === "PASSWORD_REQUIRED"
              ? { ...result, lockedOffice: await lockedOfficeFiles(files) }
              : result;
        if (runRef.current !== run) return;
        // Se dice que el archivo ha ido al servidor: el aviso de la página promete el navegador «siempre que se puede».
        show(outcome.retried && next.kind === "done" ? { ...next, notes: [t("movedToServer")] } : next);
        if (job.status !== "succeeded") return;
      }
      recordUse(spec.slug);
    } catch (err) {
      if (runRef.current !== run) return; // cancelada
      const code = err instanceof ClientToolError || err instanceof ApiError ? err.code : "INTERNAL";
      const message = err instanceof ApiError && err.message ? err.message : undefined;
      if (
        err instanceof ClientToolError &&
        (code === "PASSWORD_REQUIRED" || code === "WRONG_PASSWORD") &&
        files.some((f) => f.name === err.message)
      ) {
        setPasswordValue("");
        setAskPassword({ name: err.message, wrong: code === "WRONG_PASSWORD" });
        setState({ kind: "idle" });
        return;
      }
      // El detalle de una herramienta del navegador se traduce como los del servidor (D-336).
      const detail = err instanceof ClientToolError ? err.message : undefined;
      // Sin conexión no se ha podido repetir en el servidor algo que allí sí cabe: se dice.
      const serverHint = err instanceof ClientToolError && serverCanTake(spec, code, detail);
      const server = err instanceof ApiError;
      const lockedOffice = server && code === "PASSWORD_REQUIRED" ? await lockedOfficeFiles(files) : undefined;
      if (runRef.current !== run) return;
      show({ kind: "error", code, message, detail, server, serverHint, lockedOffice, pass: server && err.pass });
    }
  }

  // Tarea del servidor que seguía en marcha (o acababa de terminar) al recargar la página: se recupera (D-279).
  useEffect(() => {
    const stored = spec.where === "client" ? null : storedJob(spec.slug);
    if (!stored || !shouldResume(stored, justReloaded()) || filesRef.current.length) return;
    const run = ++runRef.current;
    const controller = new AbortController();
    const current = () => runRef.current === run;
    void (async () => {
      const token = await existingToken().catch(() => null);
      if (!token || !current()) return;
      abortRef.current = controller;
      const job = await resumeServerJob(
        stored.id,
        token,
        (phase) => {
          if (current()) setState({ kind: "running", phase });
        },
        controller.signal,
      ).catch((err: unknown) => {
        // Sin conexión se deja para la próxima; si ya no existe, se olvida.
        if (err instanceof ApiError && err.status === 404) forgetJob(spec.slug);
        return null;
      });
      if (!current()) return;
      if (!job || job.status === "expired" || job.status === "cancelled") {
        if (job) forgetJob(spec.slug);
        setState({ kind: "idle" });
        return;
      }
      finishJob(spec.slug);
      setState(stateOf(job, job.inputs));
    })();
    // Al salir de la página la tarea sigue en el servidor: solo se deja de mirar.
    return () => {
      if (current()) runRef.current += 1;
    };
  }, [spec.slug, spec.where]);

  // El resultado recibe el foco: el botón «Empezar» lo pierde al desactivarse y un lector de pantalla no se enteraba. Si no
  // se ve hasta «Descargar», se trae a la vista antes de pintarlo y de golpe: con el desplazamiento suave de la página, el
  // botón se iba moviendo mientras se intentaba pulsar.
  useLayoutEffect(() => {
    const heading = resultRef.current;
    if (state.kind !== "done" || !heading) return;
    heading.focus({ preventScroll: true });
    const last = heading.parentElement?.querySelector("a[download]") ?? heading;
    const top = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    if (heading.getBoundingClientRect().top < top || last.getBoundingClientRect().bottom > window.innerHeight)
      heading.scrollIntoView({ block: "center", behavior: "instant" });
  }, [state.kind]);
  // Con un error, el aviso se lee solo (role="alert") y el foco, si se había perdido (Chromium lo pasa al <body> al
  // desactivar el botón; Firefox lo deja en él), va a lo que lo arregla o a «Empezar» para volver a intentarlo.
  useEffect(() => {
    if (state.kind !== "error") return;
    const at = document.activeElement;
    if (!at || at === document.body || at === startRef.current) (remedyRef.current ?? startRef.current)?.focus();
  }, [state.kind]);
  useEffect(() => {
    const target = focusNext.current;
    if (!target) return;
    focusNext.current = null;
    (target === "chooser" ? chooserRef.current : startRef.current)?.focus();
  });

  // Las direcciones locales de los resultados ocupan memoria mientras no se sueltan (con margen para una descarga en curso).
  useEffect(() => {
    if (state.kind !== "done") return;
    const urls = state.files.filter((f) => f.local).map((f) => f.url);
    return () => {
      window.setTimeout(() => urls.forEach((u) => URL.revokeObjectURL(u)), 60_000);
    };
  }, [state]);

  async function continueWith(tool: NextTool, file: ResultFile) {
    const blob = await (await fetch(file.url)).blob();
    handOff([new File([blob], file.name, { type: file.mime })]);
    router.push(tool.href);
  }

  const running = state.kind === "running";
  const progressValue =
    state.kind === "running"
      ? state.phase.kind === "upload"
        ? state.phase.percent / 100
        : state.phase.kind === "queued"
          ? 0
          : state.phase.progress
      : 0;
  // En cola, o mientras el proceso no dice cuánto lleva, la barra corre sin valor en vez de quedarse vacía (D-300).
  const indeterminate = state.kind === "running" && state.phase.kind !== "upload" && progressValue <= 0;
  const statusText =
    state.kind === "running"
      ? state.phase.kind === "upload"
        ? t("uploading", { percent: Math.round(state.phase.percent) })
        : state.phase.kind === "queued"
          ? t("queued")
          : progressValue > 0 && progressValue < 1
            ? state.phase.kind === "running" && state.phase.minutes
              ? t("runningLeft", { percent: Math.round(progressValue * 100), minutes: state.phase.minutes })
              : t("runningPercent", { percent: Math.round(progressValue * 100) })
            : t("running")
      : "";

  // Lo que no ha salido y tiene arreglo aquí mismo (D-300): un PDF dañado va a reparar-pdf y uno con contraseña, al campo
  // de la contraseña si la herramienta lo tiene o a desbloquear-pdf; los límites del plan llevan a la oferta del pase.
  const failure = state.kind === "error" && state.code !== "PASS_REQUIRED" ? state : null;
  const pdfFiles = files.filter((f) => extOf(f.name) === "pdf");
  const passwordOption = "contrasena" in properties;
  const goFix = (href: string, which = pdfFiles) => {
    handOff(which);
    router.push(href);
  };
  const lockedOffice = failure?.lockedOffice ?? [];
  const remedy = !failure
    ? null
    : failure.server && (failure.code === "PASSWORD_REQUIRED" || failure.code === "WRONG_PASSWORD") && passwordOption
      ? { label: t("fixPassword"), run: focusPassword }
      : lockedOffice.length && fixTools?.unlockOffice
        ? { label: t("fixUnlock"), run: () => goFix(fixTools.unlockOffice!, lockedOffice) }
        : failure.server && failure.code === "PASSWORD_REQUIRED" && fixTools?.unlock && pdfFiles.length
          ? { label: t("fixUnlock"), run: () => goFix(fixTools.unlock!) }
          : failure.code === "CORRUPT_FILE" &&
              fixTools?.repair &&
              pdfFiles.length &&
              !UNREPAIRABLE.test(failure.detail ?? "")
            ? { label: t("fixRepair"), run: () => goFix(fixTools.repair!) }
            : failure.code === "NETWORK" || failure.serverHint
              ? { label: t("fixRetry"), run: () => void start() }
              : null;
  // De un PDF, el servidor pide «escribe su contraseña»; donde no hay campo para escribirla, se dice solo que está protegido.
  const failureText = !failure
    ? ""
    : failure.code === "PASSWORD_REQUIRED" && !passwordOption && pdfFiles.length && !lockedOffice.length
      ? te("PASSWORD_REQUIRED")
      : errorText(te, failure.code, failure.detail, failure.message);

  // La pestaña dice cómo va y, si se ha dejado en segundo plano, que ya está (D-313); cerrarla a medias pide confirmación.
  useTabStatus(
    state.kind === "running"
      ? {
          progress:
            state.phase.kind === "queued"
              ? t("tabQueued")
              : state.phase.kind === "upload" || (progressValue > 0 && progressValue < 1)
                ? t("tabPercent", { percent: Math.round(progressValue * 100) })
                : t("tabWorking"),
        }
      : state.kind === "done"
        ? { result: t("tabDone") }
        : failure
          ? { result: t("tabFailed") }
          : null,
  );
  useLeaveWarning(running);

  function focusPassword() {
    const field = document.querySelector<HTMLInputElement>('[data-option="contrasena"] input');
    const more = field?.closest("details");
    if (more) more.open = true;
    field?.focus();
  }

  // Las que admiten el primer archivo del resultado; si no hay ninguna, no se ofrece un desplegable vacío.
  const followUps =
    state.kind === "done" && state.files.length > 0
      ? nextTools.filter((nt) => nt.inputs.includes(extOf(state.files[0].name)))
      : [];
  // Con un PDF eran casi 80 botones seguidos: primero unos pocos y el resto al pedirlo, con el foco en el primero nuevo.
  const shownFollowUps = allFollowUps ? followUps : followUps.slice(0, FOLLOW_UPS_SHOWN);
  useEffect(() => {
    if (allFollowUps) firstMoreRef.current?.focus();
  }, [allFollowUps]);
  const inputs = state.kind === "done" ? state.inputs : [];
  const outputs =
    state.kind === "done" ? state.files.filter((f) => !f.name.endsWith(".zip") || state.files.length === 1) : [];
  const inputSize = inputs.reduce((n, f) => n + f.size, 0);
  const saving = savingOf(spec.slug, inputs, outputs);
  // Lo que no se va a rehacer por su tamaño se sabe al elegirlo: en vez del recuadro, una línea (D-318, D-319).
  const liveFiles = liveInputs(files, spec.slug);
  const cropsImage = spec.slug === "recortar-imagen" && files.length > 0;
  const hidesZones = spec.slug === "censurar-imagen" && files.length > 0;
  const turnsImage = spec.slug === "girar-imagen" && files.length > 0;
  const splitsImage = spec.slug === "dividir-imagen" && files.length > 0;
  const marksImage = spec.slug === "marca-de-agua-imagen";
  const livePreview = LIVE_PREVIEW.has(spec.slug) && liveFiles.length > 0;
  const liveTooBig = livePreview && tooBigForLive(liveFiles, LIVE_PREVIEW_MAX_MB);
  const liveImage = LIVE_IMAGE_PREVIEW.has(spec.slug) && files.length > 0;
  const imageMaxMb = liveImageMaxMb(spec.slug, files[0]);
  const liveImageTooBig = liveImage && tooBigForLive(files.slice(0, 1), imageMaxMb);
  // Las primeras salidas que se pueden ver (el ZIP de «Descargar todo», no), con lo que lleva dentro su recuadro.
  const previews = new Map(
    state.kind === "done"
      ? state.files
          .flatMap((f) => {
            const plan = previewPlan(f, state.locked);
            return plan ? [[f.url, plan] as const] : [];
          })
          .slice(0, MAX_PREVIEWS)
      : [],
  );

  function expiry(iso: string): string {
    const at = new Date(iso);
    return at.toDateString() === new Date().toDateString()
      ? tr("expiresToday", { time: at.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" }) })
      : tr("expires", {
          time: at.toLocaleString(locale, { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }),
        });
  }

  if (!enabled) return <p className="card p-4">{t("disabled")}</p>;

  return (
    <div className="flex flex-col gap-6">
      {!noFiles && (
        <div
          className="card dropzone flex flex-col items-center gap-3 p-8 text-center"
          data-dragging={dragging || undefined}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            addFiles(e.dataTransfer.files);
          }}
        >
          <p className="drop-title">{t("dropTitle")}</p>
          <p className="muted">{t("dropOr")}</p>
          <label className="btn cursor-pointer">
            {t("choose")}
            <input
              ref={chooserRef}
              type="file"
              className="sr-only"
              accept={accept}
              multiple={spec.maxFiles !== 1}
              data-drop-anywhere
              onChange={(e) => {
                if (e.target.files) addFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </label>
          <FileSources accept={spec.inputs} multiple={spec.maxFiles !== 1} onFiles={addFiles} />
          {spec.where !== "client" && needsPass(spec, values) && (
            <p className="pass-note" role="note">
              <span className="pass-chip">{t("passChip")}</span>
              {t("passNote")}
            </p>
          )}
          <p className="text-sm font-medium" style={{ color: "var(--accent-text)" }}>
            {/* Las híbridas trabajan casi siempre en el navegador: «Se borra en 1 hora» a secas hacía creer que se subía. */}
            {spec.where === "client"
              ? t("clientNotice")
              : t(spec.where === "hybrid" ? "hybridNotice" : "serverNotice", { hours: retentionHours })}
          </p>
          {fileNote && (
            <p role="alert" className="checkout-error text-sm">
              {fileNote}
            </p>
          )}
          <p className="muted text-xs">
            {t("accepted", { formats: spec.inputs.map((e) => e.toUpperCase()).join(", ") })}
          </p>
        </div>
      )}

      {files.length > 0 && (
        <FileList
          files={files}
          disabled={running}
          pdfThumbs={spec.where !== "server" && !saveData()}
          onReorder={(next) => {
            setFiles(next);
            setState({ kind: "idle" });
          }}
          onRemove={removeFile}
          onClear={() => {
            focusChooser();
            setFiles([]);
            setRanges(new Map());
            setFileNote("");
            setState({ kind: "idle" });
          }}
          badge={
            spec.slug === "superponer-pdf" || spec.slug === "solicitud-de-empleo-pdf"
              ? (_f, i) => (
                  <span
                    className="rounded px-2 py-0.5 text-xs font-medium"
                    style={{ background: "var(--color-brand-100)", color: "var(--color-brand-700)" }}
                  >
                    {spec.slug === "superponer-pdf"
                      ? i === 0
                        ? t("overlayRole")
                        : t("documentRole")
                      : t(applicationRole(i, files.length, values.primera_es_carta !== false))}
                  </span>
                )
              : undefined
          }
          extra={
            rangesByFile
              ? (f) => (
                  <span className="file-row-extra">
                    <input
                      className="field sm:w-32"
                      aria-label={`${properties.rangos["x-title"]?.[locale] ?? "rangos"} ${f.name}`}
                      placeholder="1-3, 5"
                      value={ranges.get(f) ?? ""}
                      onChange={(e) => {
                        const value = e.target.value;
                        setRanges((r) => new Map(r).set(f, value));
                      }}
                    />
                  </span>
                )
              : undefined
          }
        />
      )}

      {(spec.slug === "metadatos-pdf" || spec.slug === "eliminar-metadatos-pdf") &&
        files[0] &&
        extOf(files[0].name) === "pdf" && (
          <MetadataPanel
            file={files[0]}
            mode={spec.slug === "metadatos-pdf" ? "editar" : "eliminar"}
            onPrefill={(m) => setValues((v) => ({ ...v, ...m }))}
          />
        )}
      {Object.keys(properties).length > 0 && (
        <section aria-label={t("options")}>
          <h2 className="mb-2 font-semibold">{t("options")}</h2>
          {/* Con vista previa en vivo (D-318), la página va al lado de las opciones; en el móvil, debajo. */}
          <div
            className={
              livePreview && !liveTooBig
                ? "options-with-preview"
                : cropsImage || hidesZones || turnsImage || splitsImage
                  ? "crop-image-layout"
                  : undefined
            }
          >
            {cropsImage && (
              <ImageCropPicker
                file={files[0]}
                region={{
                  proporcion: String(values.proporcion ?? "libre"),
                  izquierda: Number(values.izquierda) || 0,
                  superior: Number(values.superior) || 0,
                  ancho: Number(values.ancho) || 0,
                  alto: Number(values.alto) || 0,
                }}
                onChange={(r) => setValues((v) => ({ ...v, ...r }))}
              />
            )}
            {turnsImage && (
              <ImageTurnPicker
                file={files[0]}
                turn={{
                  giro: Number(values.giro ?? 0) as 0 | 90 | 180 | 270,
                  voltear: String(values.voltear ?? "no") as "no",
                }}
                onChange={(turn) => setValues((v) => ({ ...v, ...turn }))}
              />
            )}
            {splitsImage && (
              <ImageSplitPreview
                file={files[0]}
                grid={{
                  modo: values.modo === "medida" ? "medida" : "partes",
                  columnas: Number(values.columnas) || 1,
                  filas: Number(values.filas) || 1,
                  proporcion: String(values.proporcion ?? "libre"),
                  ancho: Number(values.ancho) || 1,
                  alto: Number(values.alto) || 1,
                }}
              />
            )}
            {hidesZones && (
              <ImageZonesPicker
                file={files[0]}
                zones={String(values.zonas ?? "")}
                style={String(values.estilo ?? "tapar") as "tapar" | "pixelar" | "difuminar"}
                color={String(values.color ?? "#000000")}
                onChange={(zonas) => setValues((v) => ({ ...v, zonas }))}
              />
            )}
            <OptionsForm
              properties={properties}
              values={values}
              onChange={setValues}
              locale={locale}
              secretFields={spec.secretFields}
              hidden={[
                ...(rangesByFile ? ["rangos"] : []),
                ...(marksImage ? ["logo"] : []),
                ...Object.keys(preset ?? {}),
              ]}
              moreLabel={t("moreOptions")}
            />
            {marksImage && values.tipo === "imagen" && (
              <MarkLogoField
                file={logo}
                onFile={(file) => {
                  setLogo(file);
                  setValues((v) => ({ ...v, logo: file?.name ?? "" }));
                }}
              />
            )}
            {livePreview && !liveTooBig && (
              <LivePreview
                slug={spec.slug}
                files={files}
                options={cleanOptions}
                passwords={passwords}
                paused={running}
              />
            )}
          </div>
          {(liveTooBig || liveImageTooBig) && (
            <p className="live-preview-note muted text-sm">
              {liveTooBig
                ? t("livePreviewTooBig", { mb: LIVE_PREVIEW_MAX_MB })
                : t("livePreviewImageTooBig", { mb: imageMaxMb })}
            </p>
          )}
          {/* Las imágenes necesitan ancho para compararlas: debajo de las opciones (D-319). */}
          {liveImage && !liveImageTooBig && (
            <LiveImagePreview
              slug={spec.slug}
              files={files}
              extra={markLogo}
              options={cleanOptions}
              passwords={passwords}
              paused={running}
            />
          )}
          {spec.slug === "recortar-pdf" &&
            values.modo_visual === true &&
            values.automatico !== true &&
            files[0] &&
            extOf(files[0].name) === "pdf" && (
              <div className="mt-3">
                <CropPicker
                  file={files[0]}
                  passwords={passwords}
                  margins={{
                    izquierda: Number(values.izquierda) || 0,
                    superior: Number(values.superior) || 0,
                    derecha: Number(values.derecha) || 0,
                    inferior: Number(values.inferior) || 0,
                  }}
                  onChange={(m) => setValues((v) => ({ ...v, ...m }))}
                />
              </div>
            )}
        </section>
      )}

      {isAi && <AiPanel slug={spec.slug} refresh={aiRefresh} onChange={onAiChange} />}

      <div className="flex flex-wrap items-center gap-3">
        <button
          ref={startRef}
          type="button"
          className={state.kind === "done" ? "btn-secondary btn" : "btn"}
          disabled={running || (!noFiles && files.length === 0) || missingRequired || (isAi && !ai.ready)}
          onClick={() => void start()}
        >
          {noFiles && spec.where === "client" ? tp("generate") : t("run")}
        </button>
        {running && (
          <button type="button" className="btn-secondary btn" onClick={cancel}>
            {t("cancel")}
          </button>
        )}
      </div>
      <div ref={turnstileBox} aria-live="polite" />

      {/* Al lector de pantalla, solo el cambio de fase (subiendo, en cola, procesando): con el porcentaje dentro de la zona
          viva repetía «Procesando… 12 %, 13 %, 14 %…». El porcentaje está en la barra. La zona está siempre en la página:
          una que aparece ya con su texto no siempre se anuncia. */}
      <p role="status" className="sr-only">
        {state.kind === "running"
          ? state.phase.kind === "upload"
            ? t("uploadStarted")
            : state.phase.kind === "queued"
              ? t("queued")
              : t("running")
          : ""}
      </p>
      {running && (
        <div className="flex flex-col gap-2">
          <span aria-hidden="true">{statusText}</span>
          <progress
            className="w-full"
            max={1}
            value={indeterminate ? undefined : progressValue}
            aria-label={t("progress")}
          />
        </div>
      )}

      {askPassword && (
        <form
          className="card flex flex-wrap items-end gap-2 p-4"
          onSubmit={(e) => {
            e.preventDefault();
            const next = { ...passwords, [askPassword.name]: passwordValue };
            setPasswords(next);
            void start(next);
          }}
        >
          {/* La etiqueta dice siempre de qué archivo es la contraseña; al equivocarse, antes la cambiaba por el aviso. */}
          <p role="alert" className="w-full text-sm">
            {askPassword.wrong ? te("WRONG_PASSWORD") : te("PASSWORD_REQUIRED")}
          </p>
          <div className="flex flex-1 flex-col gap-1">
            <label htmlFor="contrasena-archivo" className="text-sm font-medium">
              {t("passwordFor", { name: askPassword.name })}
            </label>
            {/* El cuadro sale al pedir la contraseña: se escribe en él directamente. */}
            <PasswordInput
              id="contrasena-archivo"
              show={t("showPassword")}
              hide={t("hidePassword")}
              // oxlint-disable-next-line jsx-a11y/no-autofocus
              autoFocus
              aria-invalid={askPassword.wrong || undefined}
              value={passwordValue}
              onChange={(e) => setPasswordValue(e.target.value)}
            />
          </div>
          <button className="btn" type="submit">
            {t("run")}
          </button>
        </form>
      )}

      {state.kind === "error" && state.code === "PASS_REQUIRED" && <PassOffer />}
      {failure && (
        <div className="tool-failure" data-tool-failure={failure.code}>
          <p role="alert">
            {failureText}
            {failure.serverHint && ` ${t("hybridOffline")}`}
          </p>
          {remedy && (
            <button ref={remedyRef} type="button" className="btn-secondary btn" onClick={remedy.run}>
              {remedy.label}
            </button>
          )}
        </div>
      )}
      {failure?.pass && <PassOffer reason="limit" />}

      {state.kind === "done" && (
        <section aria-label={t("result")} className="card flex flex-col gap-4 p-4">
          <h2 ref={resultRef} tabIndex={-1} className="text-lg font-semibold outline-none">
            {t("result")}
          </h2>
          {state.display && (
            <ul className="flex flex-col gap-2">
              {state.display.map((value, i) => (
                <li key={i} className="flex items-center gap-2">
                  <code className="field flex-1 break-all font-mono">{value}</code>
                  <button
                    type="button"
                    className="btn-secondary btn"
                    onClick={() => {
                      // Sin portapapeles (página sin HTTPS, permiso denegado) antes decía «Copiado» igualmente.
                      void (navigator.clipboard?.writeText(value) ?? Promise.reject(new Error("clipboard"))).then(
                        () => setCopied({ index: i, ok: true }),
                        () => setCopied({ index: i, ok: false }),
                      );
                    }}
                  >
                    {copied?.index === i && copied.ok ? t("copied") : t("copy")}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {state.display && (
            <p role="status" className={copied && !copied.ok ? "checkout-error text-sm" : "sr-only"}>
              {copied ? (copied.ok ? t("copied") : t("copyFailed")) : ""}
            </p>
          )}
          {state.files.length > 0 && inputSize > 0 && (
            <p className="muted text-sm">
              {t("before")}: {formatSize(inputSize, locale)} · {t("after")}:{" "}
              {formatSize(
                outputs.reduce((n, f) => n + f.size, 0),
                locale,
              )}
              {saving > 0 && (
                <>
                  {" "}
                  · <span className="result-saving">{tr("saving", { percent: saving })}</span>
                </>
              )}
            </p>
          )}
          <ul className="flex flex-col gap-3">
            {allFirst(state.files).map((f) => {
              const many = state.files.length > 1;
              const zipAll = f === zipOfAll(state.files);
              const preview = previews.get(f.url);
              return (
                <li key={f.url} className="result-file">
                  <span className="result-file-name">
                    {/* Si no cabe, se recorta el nombre y no la extensión. */}
                    <span title={f.name}>
                      <span>{nameParts(f.name)[0]}</span>
                      <span>{nameParts(f.name)[1]}</span>
                    </span>
                    <span className="muted text-sm">{formatSize(f.size, locale)}</span>
                  </span>
                  {/* El nombre accesible sigue diciendo qué archivo baja: con varios, «Descargar» solo no distinguiría. */}
                  <a
                    className={many && !zipAll && zipOfAll(state.files) ? "btn-secondary btn" : "btn"}
                    href={f.url}
                    download={f.name}
                    rel="noopener"
                    aria-label={`${zipAll ? t("downloadAll") : t("download")} · ${f.name}`}
                  >
                    {zipAll ? t("downloadAll") : t("download")}
                  </a>
                  {/* En la fila del ZIP, «Compartir todos» comparte los archivos sueltos. */}
                  <ResultActions file={f} all={zipAll} shareFiles={zipAll ? state.files.filter((o) => o !== f) : [f]} />
                  {f.name.toLowerCase().endsWith(".pdf") && (
                    <button type="button" className="btn-secondary btn" onClick={() => void printPdf(f.url)}>
                      {t("print")}
                    </button>
                  )}
                  {f.note === "NOT_SMALLER" && <span className="text-sm">{tr("notSmaller")}</span>}
                  {f.note && f.note !== "NOT_SMALLER" && f.note !== "zip" && (
                    <span className="muted w-full text-sm">{f.note}</span>
                  )}
                  {/* Con un solo archivo, los avisos van aquí y no tras la vista previa, donde en un móvil no se ven. */}
                  {!many &&
                    state.notes.map((n) => (
                      <p key={n} className="muted w-full text-sm">
                        {n}
                      </p>
                    ))}
                  <CloudSave url={f.url} name={f.name} local={f.local} />
                  {!f.local && state.jobId && f.position !== undefined && hasSession() && (
                    <MailShare jobId={state.jobId} position={f.position} />
                  )}
                  {spec.slug === "compartir-pdf" && !f.local && state.jobId && f.position !== undefined && (
                    <LinkShare jobId={state.jobId} position={f.position} />
                  )}
                  {/* La vista previa, debajo de «Descargar»: con un solo archivo, nada de lo que llega tarde queda encima
                      del botón. Con varios, el recuadro tiene su alto desde el principio y no empuja las filas de debajo. */}
                  {preview && (
                    <figure
                      className="result-preview"
                      data-preview={preview}
                      data-compact={many || undefined}
                      data-long={(preview === "text" && f.size > TEXT_PREVIEW_BYTES) || undefined}
                    >
                      {preview === "locked" ? (
                        <PreviewNote reason="locked" name={f.name} />
                      ) : (
                        <ResultPreview file={f} kind={preview} compact={many} />
                      )}
                    </figure>
                  )}
                </li>
              );
            })}
          </ul>
          {state.files.length !== 1 &&
            state.notes.map((n) => (
              <p key={n} className="muted text-sm">
                {n}
              </p>
            ))}
          {spec.slug === "imprimir-pdf" && <PrintExtras files={state.files} />}
          {spec.slug === "folleto-pdf" && files[0] && state.files.some((f) => f.local && f.name.endsWith(".pdf")) && (
            <BookletPreview
              input={files[0]}
              passwords={passwords}
              keepBackCover={values.contraportada_al_final !== false}
              manual={values.salida === "manual"}
              outputUrl={state.files.find((f) => f.local && f.name.endsWith(".pdf"))!.url}
            />
          )}
          {state.expiresAt && <p className="muted text-sm">{expiry(state.expiresAt)}</p>}
          {followUps.length > 0 && (
            <details>
              <summary className="cursor-pointer font-medium">{t("continueWith")}</summary>
              <div className="mt-2 flex flex-wrap gap-2">
                {shownFollowUps.map((nt, i) => (
                  <button
                    key={nt.slug}
                    ref={i === FOLLOW_UPS_SHOWN ? firstMoreRef : undefined}
                    type="button"
                    className="btn-secondary btn"
                    onClick={() => void continueWith(nt, state.files[0])}
                  >
                    {nt.name}
                  </button>
                ))}
                {shownFollowUps.length < followUps.length && (
                  <button type="button" className="btn-secondary btn" onClick={() => setAllFollowUps(true)}>
                    {t("moreFollowUps", { count: followUps.length - shownFollowUps.length })}
                  </button>
                )}
              </div>
            </details>
          )}
          {pdfaHref && files.length > 0 && (
            <button
              type="button"
              className="btn self-start"
              onClick={() => {
                handOff(files);
                router.push(pdfaHref);
              }}
            >
              {t("convertToPdfa")}
            </button>
          )}
          <button
            type="button"
            className="btn-secondary btn self-start"
            onClick={() => {
              forgetJob(spec.slug);
              focusChooser();
              setFiles([]);
              setRanges(new Map());
              setFileNote("");
              setState({ kind: "idle" });
            }}
          >
            {t("startOver")}
          </button>
        </section>
      )}
    </div>
  );
}
