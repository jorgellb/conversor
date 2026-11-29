"use client";

import { api, ApiError } from "./api-client";
import { getConfig } from "./runtime";

export interface JobOutput {
  name: string;
  size: number;
  mime: string;
  note: string | null;
  url: string;
  url_expires_in: number;
}

export interface JobView {
  id: string;
  tool: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled" | "expired";
  progress: number;
  message: string | null;
  error: { code: string; message: string } | null;
  expires_at: string | null;
  inputs: { name: string; size: number }[];
  outputs: JobOutput[];
}

export type Phase = { kind: "upload"; percent: number } | { kind: "queued" } | { kind: "running"; progress: number };

/** Subida reanudable por tus con Uppy (2): devuelve los upload_id que asigna el gancho pre-create. */
export async function uploadFiles(files: File[], tool: string, token: string, onPercent: (p: number) => void, signal: AbortSignal): Promise<string[]> {
  // Uppy y tus-js-client (unos 30 KB comprimidos) se cargan al subir, no al abrir la página (1.3, D-189).
  const [{ uploadUrl, uploadChunkBytes }, { default: Uppy }, { default: Tus }] = await Promise.all([
    getConfig(), import("@uppy/core"), import("@uppy/tus")]);
  const uppy = new Uppy({ autoProceed: false, allowMultipleUploadBatches: false });
  uppy.use(Tus, {
    endpoint: uploadUrl,
    headers: { Authorization: `Bearer ${token}` },
    chunkSize: uploadChunkBytes,
    retryDelays: [0, 1000, 3000, 5000],
    removeFingerprintOnSuccess: true,
    allowedMetaFields: ["filename", "tool"],
  });
  for (const file of files) uppy.addFile({ name: file.name, type: file.type, data: file, meta: { filename: file.name, tool } });
  // Uppy limita la frecuencia del evento «progress» y emite el último aviso con retraso, a veces cuando la subida ya ha
  // terminado: ese aviso tardío volvía a poner la página en «Subiendo…» y borraba el resultado o la conversación de
  // chat-pdf. Después de la subida no se atiende ninguno más.
  let finished = false;
  const progress = (p: number) => {
    if (!finished) onPercent(p);
  };
  uppy.on("progress", progress);
  signal.addEventListener("abort", () => uppy.cancelAll());
  const result = await uppy.upload().finally(() => {
    finished = true;
    uppy.off("progress", progress);
  });
  const failed = result?.failed ?? [];
  if (failed.length) {
    const body = failed[0].response?.body as { error?: { code?: string; message?: string } } | undefined;
    uppy.destroy();
    throw new ApiError(body?.error?.code ?? "NETWORK", body?.error?.message ?? "", failed[0].response?.status ?? 0);
  }
  const ids = (result?.successful ?? []).map((f) => (f.response?.uploadURL ?? f.tus?.uploadUrl ?? "").split("/").filter(Boolean).pop() ?? "");
  uppy.destroy();
  return ids;
}

/** Progreso por Server-Sent Events con fetch (EventSource no admite la cabecera Authorization). */
async function followEvents(jobId: string, token: string, onPhase: (p: Phase) => void, signal: AbortSignal): Promise<JobView | null> {
  const { apiUrl } = await getConfig();
  const res = await fetch(`${apiUrl}/v1/jobs/${jobId}/events`, { headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" }, signal });
  if (!res.ok || !res.body) return null;
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let last: JobView | null = null;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const data = chunk.split("\n").filter((l) => l.startsWith("data: ")).map((l) => l.slice(6)).join("\n");
      if (!data) continue;
      last = JSON.parse(data) as JobView;
      onPhase(last.status === "queued" ? { kind: "queued" } : { kind: "running", progress: last.progress ?? 0 });
      if (["succeeded", "failed", "cancelled", "expired"].includes(last.status)) return last;
    }
  }
  return last;
}

export async function runServerJob(
  tool: string,
  files: File[],
  options: Record<string, unknown>,
  token: string,
  onPhase: (p: Phase) => void,
  signal: AbortSignal,
  extra?: { ai_consent?: boolean },
): Promise<JobView> {
  // Las herramientas sin archivos (web-a-pdf) crean el trabajo directamente.
  const uploadIds = files.length ? await uploadFiles(files, tool, token, (percent) => onPhase({ kind: "upload", percent }), signal) : [];
  if (signal.aborted) throw new ApiError("CANCELLED", "", 0);
  const job = await api<JobView>("/v1/jobs", { method: "POST", token, body: { tool, upload_ids: uploadIds, options, ...extra } });
  rememberJob(tool, job.id);
  return follow(job, token, onPhase, signal);
}

const DONE = ["succeeded", "failed", "cancelled", "expired"];

/** Sigue una tarea hasta que termina; al cancelar, la para también en el servidor. */
async function follow(started: JobView, token: string, onPhase: (p: Phase) => void, signal: AbortSignal): Promise<JobView> {
  let job = started;
  // Cancelar también en el servidor: si no, el trabajo seguía y la cola se llenaba de tareas que nadie espera (D-277).
  const id = job.id;
  const cancel = () => void api(`/v1/jobs/${id}`, { method: "DELETE", token }).catch(() => undefined);
  if (signal.aborted) {
    cancel();
    throw new ApiError("CANCELLED", "", 0);
  }
  signal.addEventListener("abort", cancel, { once: true });
  if (!DONE.includes(job.status)) {
    onPhase({ kind: "queued" });
    const final = await followEvents(job.id, token, onPhase, signal).catch(() => null);
    job = final && DONE.includes(final.status) ? final : job;
    // Si el flujo se corta (proxy, red), se consulta el estado hasta que termine.
    while (!DONE.includes(job.status)) {
      if (signal.aborted) throw new ApiError("CANCELLED", "", 0);
      await new Promise((r) => setTimeout(r, 2000));
      job = await api<JobView>(`/v1/jobs/${job.id}`, { token });
      onPhase(job.status === "queued" ? { kind: "queued" } : { kind: "running", progress: job.progress ?? 0 });
    }
  }
  signal.removeEventListener("abort", cancel);
  if (job.status === "succeeded" && !job.outputs.length) job = await api<JobView>(`/v1/jobs/${job.id}`, { token });
  return job;
}

// Tarea en curso de cada herramienta, en esta pestaña (D-279): al recargar o volver a la página se recupera. Solo el
// identificador; sessionStorage se vacía al cerrar la pestaña.
const KEY = "conversor:tarea:";
const KEEP_MS = 24 * 3_600_000;
interface Stored { id: string; at: number; done?: boolean }

function rememberJob(tool: string, id: string): void {
  try {
    window.sessionStorage.setItem(KEY + tool, JSON.stringify({ id, at: Date.now() } satisfies Stored));
  } catch { /* sin almacenamiento */ }
}

export function storedJob(tool: string): Stored | null {
  try {
    const value = JSON.parse(window.sessionStorage.getItem(KEY + tool) ?? "null") as Stored | null;
    return value && Date.now() - value.at < KEEP_MS ? value : null;
  } catch {
    return null;
  }
}

export function finishJob(tool: string): void {
  const value = storedJob(tool);
  if (!value) return;
  try {
    window.sessionStorage.setItem(KEY + tool, JSON.stringify({ ...value, done: true }));
  } catch { /* sin almacenamiento */ }
}

export function forgetJob(tool: string): void {
  try {
    window.sessionStorage.removeItem(KEY + tool);
  } catch { /* sin almacenamiento */ }
}

/** Si hay una tarea que recuperar: en marcha, siempre; terminada, solo al recargar la página (no al volver otro día a por otra). */
export function shouldResume(stored: Stored | null, reloaded: boolean): boolean {
  return stored !== null && (!stored.done || reloaded);
}

/** La página se acaba de recargar (o se ha vuelto a ella con «atrás»), no se ha llegado navegando por la web. */
export function justReloaded(): boolean {
  const entry = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
  return (entry?.type === "reload" || entry?.type === "back_forward") && performance.now() < 15_000;
}

/** Recupera una tarea por su id y la sigue hasta el final. */
export async function resumeServerJob(id: string, token: string, onPhase: (p: Phase) => void, signal: AbortSignal): Promise<JobView> {
  const job = await api<JobView>(`/v1/jobs/${id}`, { token });
  return DONE.includes(job.status) ? job : follow(job, token, onPhase, signal);
}
