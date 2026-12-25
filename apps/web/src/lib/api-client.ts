"use client";

import { getConfig } from "./runtime";

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    /** Si con el pase de 24 horas esto habría salido: lo dice el servidor, y solo entonces se ofrece (D-426). */
    readonly pass = false,
  ) {
    super(message);
  }
}

/** El motivo de un rechazo, como lo da la API. */
export interface Rejection {
  code?: string;
  message?: string;
  pass?: boolean;
}

/** Llamada a la API pública: autenticación solo por la cabecera Authorization (5.1). */
export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown; token?: string | null; locale?: string } = {},
): Promise<T> {
  const { apiUrl } = await getConfig().catch(() => {
    throw new ApiError("NETWORK", "", 0);
  });
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Accept-Language": init.locale ?? document.documentElement.lang ?? "es",
  };
  if (init.token) headers.Authorization = `Bearer ${init.token}`;
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(`${apiUrl}${path}`, {
      method: init.method ?? "GET",
      headers,
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    });
  } catch {
    throw new ApiError("NETWORK", "", 0);
  }
  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as { error?: Rejection };
    // Sin cuerpo de la API (502, 503 o 504 del proxy con la API caída o reiniciándose) es un corte, no un fallo: se dice
    // «Problema de conexión» y no «Algo ha fallado» (D-336).
    const down = res.status >= 502 && res.status <= 504;
    throw new ApiError(
      data.error?.code ?? (down ? "NETWORK" : "INTERNAL"),
      data.error?.message ?? "",
      res.status,
      data.error?.pass,
    );
  }
  return (await res.json()) as T;
}
