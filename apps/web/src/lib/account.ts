// Panel de la cuenta (D-279): vistas, formatos y datos que comparten sus partes. Sin React, para poder probarlo.

export const VIEWS = ["resumen", "archivos", "compartidos", "compras", "perfil", "privacidad"] as const;
export type View = (typeof VIEWS)[number];

/** Los apartados de la página anterior siguen valiendo como enlace (correos, «Ver la factura», marcadores). */
const OLD: Record<string, View> = {
  pase: "compras",
  facturas: "compras",
  pedidos: "compras",
  "datos-facturacion": "compras",
  uso: "resumen",
  historial: "archivos",
  // Los recibos del pase en inglés enlazaban a `#invoices` hasta D-306, y ese enlace abría el resumen.
  invoices: "compras",
};

export function viewOfHash(hash: string): View {
  const id = hash.replace(/^#/, "");
  return (VIEWS as readonly string[]).includes(id) ? (id as View) : (OLD[id] ?? "resumen");
}

export function formatBytes(bytes: number, locale: string): string {
  const units = ["B", "KB", "MB", "GB"];
  let v = bytes;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v.toLocaleString(locale, { maximumFractionDigits: i && v < 100 ? 1 : 0 })} ${units[i]}`;
}

/**
 * Qué decir si no se ha podido borrar la cuenta: la API pide haber entrado hace menos de 24 h (`REAUTH_REQUIRED`), y eso
 * se arregla volviendo a entrar; lo demás, reintentando.
 */
export function deletionFailure(err: unknown): "stale" | "error" {
  return (err as { code?: unknown } | null)?.code === "REAUTH_REQUIRED" ? "stale" : "error";
}

/** «3 h 20 min», «12 min» o vacío si ya ha pasado. */
export function timeLeft(iso: string, now = Date.now()): string {
  const ms = new Date(iso).getTime() - now;
  if (!(ms > 0)) return "";
  const minutes = Math.max(1, Math.floor(ms / 60_000));
  const days = Math.floor(minutes / 1440);
  const h = Math.floor((minutes % 1440) / 60);
  const m = minutes % 60;
  if (days) return h ? `${days} d ${h} h` : `${days} d`;
  return h ? (m ? `${h} h ${m} min` : `${h} h`) : `${m} min`;
}

/** Navegador y sistema de una sesión, para reconocerla. No pretende ser exacto: si no se sabe, vacío. */
export function parseDevice(ua: string | null | undefined): { browser: string; os: string } {
  const s = ua ?? "";
  const browser = /Edg(e|A|iOS)?\//.test(s)
    ? "Edge"
    : /OPR\/|Opera/.test(s)
      ? "Opera"
      : /SamsungBrowser/.test(s)
        ? "Samsung Internet"
        : /Firefox\/|FxiOS/.test(s)
          ? "Firefox"
          : /Chrome\/|CriOS|Chromium/.test(s)
            ? "Chrome"
            : /Safari\//.test(s)
              ? "Safari"
              : "";
  const os = /iPhone|iPad|iPod/.test(s)
    ? "iOS"
    : /Android/.test(s)
      ? "Android"
      : /Windows/.test(s)
        ? "Windows"
        : /Mac OS X|Macintosh/.test(s)
          ? "macOS"
          : /CrOS/.test(s)
            ? "ChromeOS"
            : /Linux/.test(s)
              ? "Linux"
              : "";
  return { browser, os };
}

/** Tope redondo del eje: el primer número «limpio» que no queda por debajo del máximo. */
export function niceMax(value: number): number {
  if (value <= 4) return 4;
  const power = 10 ** Math.floor(Math.log10(value));
  for (const step of [1, 2, 4, 5, 10]) if (step * power >= value) return step * power;
  return 10 * power;
}

export interface UsageItem {
  used: number;
  limit: number;
  reset_at?: string;
}
export type Usage = Record<"light" | "heavy" | "ai", UsageItem>;
export interface UsageDay {
  date: string;
  light: number;
  heavy: number;
  ai: number;
}
export interface JobOutputRow {
  name: string;
  size: number;
  mime: string;
  url: string;
}
export interface JobRow {
  id: string;
  tool: string;
  status: string;
  progress: number;
  created_at: string;
  expires_at: string | null;
  error: { code: string; message: string } | null;
  inputs: { name: string; size: number }[];
  outputs: JobOutputRow[];
}
export interface Retention {
  hours: number;
  wanted: number | null;
  max: number;
}
export interface Overview {
  plan: string;
  base_plan: string;
  pass_until: string | null;
  usage: Usage;
  running: number;
  retention: Retention;
  recent: JobRow[];
  files: { tasks: number; count: number; bytes: number; next_expiry: string | null };
  shares: { active: number; downloads: number };
  signatures: { open: number; completed: number };
}
export type ToolMap = Record<string, { name: string; href: string }>;

export const LIVE = new Set(["queued", "running"]);

/** Lo que se puede descargar aún de una tarea. */
export function available(job: JobRow, now = Date.now()): boolean {
  return (
    job.status === "succeeded" &&
    job.outputs.length > 0 &&
    (!job.expires_at || new Date(job.expires_at).getTime() > now)
  );
}
