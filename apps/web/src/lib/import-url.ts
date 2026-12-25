"use client";

// Añadir un archivo desde un enlace (D-298). El navegador no puede leer un archivo de otro servidor, así que lo descarga la
// API (`/v1/import/url`, con sesión) y lo devuelve tal cual: aquí se convierte en un `File` como si se hubiera elegido.
import { ApiError, type Rejection } from "./api-client";
import { getConfig } from "./runtime";

/** `https://…` bien escrito; sin esquema se entiende https, como en la API. */
export function normalizeLink(text: string): string | null {
  const value = text.trim();
  if (!value || /\s/.test(value)) return null;
  try {
    const url = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(value) ? value : `https://${value}`);
    return (url.protocol === "http:" || url.protocol === "https:") && url.hostname.includes(".")
      ? url.toString()
      : null;
  } catch {
    return null;
  }
}

export async function importFromUrl(url: string, token: string, signal?: AbortSignal): Promise<File> {
  const { apiUrl } = await getConfig().catch(() => {
    throw new ApiError("NETWORK", "", 0);
  });
  let res: Response;
  try {
    res = await fetch(`${apiUrl}/v1/import/url`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        "Accept-Language": document.documentElement.lang || "es",
      },
      body: JSON.stringify({ url }),
      signal,
    });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new ApiError("NETWORK", "", 0);
  }
  if (!res.ok) {
    const data = (await res.json().catch(() => ({}))) as { error?: Rejection };
    throw new ApiError(data.error?.code ?? "INTERNAL", data.error?.message ?? "", res.status, data.error?.pass);
  }
  let name = "";
  try {
    name = decodeURIComponent(res.headers.get("X-File-Name") ?? "");
  } catch {
    name = "";
  }
  let blob: Blob;
  try {
    blob = await res.blob();
  } catch (err) {
    if (signal?.aborted) throw err;
    // La API corta la descarga si el archivo pasa del máximo sin haberlo avisado, o si el otro servidor se cae a medias.
    throw new ApiError("URL_UNREACHABLE", "", 0);
  }
  return new File([blob], name || "archivo");
}
