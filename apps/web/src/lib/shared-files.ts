"use client";

// Archivos que llegan a convertir-archivo desde fuera de la web, con la app instalada (D-310): «Compartir» en Android
// (los guarda el service worker y la página los recoge con el número del envío) y «Abrir con» en Chromium de escritorio.
const SHARED = "conversor-compartido";

/** Los archivos del envío `id`, que se borran al recogerlos. Vacío si no existe (ya recogido, o «0»: no llegaron). */
export async function takeShared(id: string): Promise<File[]> {
  if (!/^[a-z0-9]+$/.test(id) || id === "0" || !("caches" in window)) return [];
  const cache = await caches.open(SHARED);
  const prefix = `/compartido/${id}/`;
  const keys = (await cache.keys())
    .map((request) => ({ request, path: new URL(request.url).pathname }))
    .filter((k) => k.path.startsWith(prefix))
    .sort((a, b) => Number(a.path.slice(prefix.length)) - Number(b.path.slice(prefix.length)));
  const files: File[] = [];
  for (const { request } of keys) {
    const response = await cache.match(request);
    if (!response) continue;
    const blob = await response.blob();
    files.push(new File([blob], decodeURIComponent(response.headers.get("X-Name") || "archivo"), { type: blob.type }));
  }
  await Promise.all(keys.map((k) => cache.delete(k.request)));
  return files;
}

type LaunchParams = { files?: readonly { kind: string; getFile?: () => Promise<File> }[] };
type LaunchQueue = { setConsumer(consumer: (params: LaunchParams) => void): void };

/** «Abrir con» (file_handlers del manifiesto): Chromium pasa los archivos por `launchQueue` al abrir la página. */
export function onLaunchFiles(take: (files: File[]) => void): void {
  const queue = (window as unknown as { launchQueue?: LaunchQueue }).launchQueue;
  queue?.setConsumer((params) => {
    const handles = (params.files ?? []).filter((h) => h.kind === "file" && h.getFile);
    if (!handles.length) return;
    void Promise.all(handles.map((h) => h.getFile!())).then(take, () => undefined);
  });
}
