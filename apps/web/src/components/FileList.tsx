"use client";

// Los archivos elegidos (D-316). Cada uno con su miniatura (la imagen o, en las herramientas que trabajan en el navegador,
// la primera página del PDF) y lo que hace falta para ponerlos en orden: páginas, medidas o si pide contraseña. El orden se
// cambia arrastrando el asa, con ↑ y ↓ (también con el teclado) o por nombre de una vez.
import { useLocale, useTranslations } from "next-intl";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";

import { askViewer, askWorker, ClientToolError } from "@/lib/client-runner";
import { extOf, formatSize, nameParts } from "@/lib/file-name";

interface Thumb {
  url: string | null;
  pages?: number;
  width?: number;
  height?: number;
  locked?: boolean;
}

/** Lado mayor de la miniatura en píxeles: 48 de CSS en una pantalla de densidad 2. */
const THUMB_PX = 96;
const IMAGE_THUMB = new Set(["jpg", "png", "webp", "gif", "bmp", "avif", "tiff", "heic", "heif"]);
/** Más que esto no se decodifica ni se abre solo para la miniatura. */
const IMAGE_THUMB_MAX = 50 * 1024 * 1024;
const PDF_THUMB_MAX = 100 * 1024 * 1024;
/**
 * Ni más píxeles que esto: la miniatura se decodifica en la página, y un PNG de 20 000 × 20 000 que ocupa 1 MB pedía
 * 1,6 GB. Se enseñan sus medidas, leídas de la cabecera; la herramienta dice después si puede con ella.
 */
const IMAGE_THUMB_PIXELS = 50_000_000;
/** Si el motor se ha caído (o se ha cancelado una tarea y con ella el worker), la lista no se queda esperando. */
const THUMB_TIMEOUT_MS = 20_000;

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then(
      (v) => {
        clearTimeout(timer);
        resolve(v);
      },
      (e) => {
        clearTimeout(timer);
        reject(e);
      },
    );
  });
}

async function canvasUrl(source: CanvasImageSource, width: number, height: number): Promise<string | null> {
  const k = Math.min(1, THUMB_PX / Math.max(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width * k));
  canvas.height = Math.max(1, Math.round(height * k));
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
  return blob ? URL.createObjectURL(blob) : null;
}

/** La imagen, reducida aquí: se decodifica una sola vez y lo que queda en memoria es la miniatura. */
async function imageThumb(file: File): Promise<Thumb> {
  // La lectura de la cabecera va aparte: solo hace falta con una imagen elegida, no en todas las herramientas.
  const { imageSize } = await import("@conversor/client-tools/sniff");
  const size = imageSize(new Uint8Array(await file.slice(0, 256 * 1024).arrayBuffer()));
  if (size && size.width * size.height > IMAGE_THUMB_PIXELS) return { url: null, ...size };
  const bitmap = await createImageBitmap(file);
  try {
    return { url: await canvasUrl(bitmap, bitmap.width, bitmap.height), width: bitmap.width, height: bitmap.height };
  } finally {
    bitmap.close();
  }
}

/** La primera página con el mismo motor del lector, y el documento se cierra en cuanto se ha pintado. */
async function pdfThumb(file: File): Promise<Thumb> {
  let doc: { docId: string; pages: { width: number; height: number }[] };
  try {
    doc = await askWorker("__open", file);
  } catch (err) {
    if (err instanceof ClientToolError && (err.code === "PASSWORD_REQUIRED" || err.code === "WRONG_PASSWORD"))
      return { url: null, locked: true };
    throw err;
  }
  try {
    const first = doc.pages[0];
    if (!first) return { url: null, pages: 0 };
    const { bitmap } = await askViewer<{ bitmap: ImageBitmap }>("__page", {
      docId: doc.docId,
      index: 0,
      scale: THUMB_PX / Math.max(first.width, first.height),
    });
    try {
      return { url: await canvasUrl(bitmap, bitmap.width, bitmap.height), pages: doc.pages.length };
    } finally {
      bitmap.close();
    }
  } finally {
    void askViewer("__close", { docId: doc.docId }).catch(() => undefined);
  }
}

function makeThumb(file: File, pdf: boolean): Promise<Thumb> {
  const ext = extOf(file.name);
  if (ext === "svg") return Promise.resolve({ url: URL.createObjectURL(file) });
  if (IMAGE_THUMB.has(ext) && file.size <= IMAGE_THUMB_MAX)
    return withTimeout(imageThumb(file), THUMB_TIMEOUT_MS).catch(() => ({ url: null }));
  if (ext === "pdf" && pdf && file.size <= PDF_THUMB_MAX)
    return withTimeout(pdfThumb(file), THUMB_TIMEOUT_MS).catch(() => ({ url: null }));
  return Promise.resolve({ url: null });
}

/**
 * Las miniaturas de la lista, de una en una (veinte fotos de 12 megapíxeles a la vez no caben en la memoria de un móvil).
 * Se guardan por archivo: cambiar el orden no las rehace, y quitar un archivo suelta la suya.
 */
function useThumbnails(files: File[], pdf: boolean, paused: boolean): Map<File, Thumb> {
  const cache = useRef(new Map<File, Thumb>());
  const pending = useRef(new Map<File, Promise<Thumb>>());
  const latest = useRef(files);
  latest.current = files;
  const [, setVersion] = useState(0);
  useEffect(() => {
    for (const [f, thumb] of cache.current) {
      if (files.includes(f)) continue;
      if (thumb.url) URL.revokeObjectURL(thumb.url);
      cache.current.delete(f);
    }
    if (paused) return;
    let stop = false;
    void (async () => {
      for (const f of files) {
        if (stop) return;
        if (cache.current.has(f)) continue;
        let job = pending.current.get(f);
        if (!job) {
          job = makeThumb(f, pdf);
          pending.current.set(f, job);
        }
        const thumb = await job;
        pending.current.delete(f);
        if (cache.current.has(f)) continue;
        if (!latest.current.includes(f)) {
          if (thumb.url) URL.revokeObjectURL(thumb.url);
          continue;
        }
        cache.current.set(f, thumb);
        setVersion((v) => v + 1);
      }
    })();
    return () => {
      stop = true;
    };
  }, [files, pdf, paused]);
  useEffect(
    () => () => {
      latest.current = [];
      for (const thumb of cache.current.values()) if (thumb.url) URL.revokeObjectURL(thumb.url);
      cache.current.clear();
    },
    [],
  );
  return cache.current;
}

/** Clave estable de cada archivo: con la posición, al reordenar se rehacían las filas y el foco saltaba a otro archivo. */
function useFileKeys(): (file: File) => string {
  const ids = useRef(new WeakMap<File, number>());
  const next = useRef(0);
  return (file) => {
    let id = ids.current.get(file);
    if (id === undefined) {
      id = ++next.current;
      ids.current.set(file, id);
    }
    return String(id);
  };
}

function moved<T>(list: T[], from: number, to: number): T[] {
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

interface Drag {
  file: File;
  key: string;
  /** Distancia del puntero al borde de arriba de la fila al cogerla. */
  grab: number;
  y: number;
  shift: number;
  frame: number;
}

export function FileList({
  files,
  disabled,
  pdfThumbs,
  onReorder,
  onRemove,
  onClear,
  badge,
  extra,
}: {
  files: File[];
  disabled: boolean;
  /** Miniatura de los PDF: solo donde el motor ya hace falta (herramientas del navegador) y sin «ahorro de datos». */
  pdfThumbs: boolean;
  onReorder: (next: File[]) => void;
  onRemove: (index: number) => void;
  onClear: () => void;
  badge?: (file: File, index: number) => ReactNode;
  extra?: (file: File, index: number) => ReactNode;
}) {
  const t = useTranslations("tool");
  const locale = useLocale();
  const thumbs = useThumbnails(files, pdfThumbs, disabled);
  const keyOf = useFileKeys();
  const rows = useRef(new Map<string, HTMLLIElement>());
  const filesRef = useRef(files);
  filesRef.current = files;
  const drag = useRef<Drag | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const [announce, setAnnounce] = useState("");
  const refocus = useRef<{ key: string; dir: "up" | "down" | "remove" } | null>(null);
  const movable = files.length > 1;

  /** La fila cogida sigue al puntero, y cambia de sitio al pasar el centro de la de al lado. */
  const follow = () => {
    const d = drag.current;
    const li = d && rows.current.get(d.key);
    if (!d || !li) return;
    const list = filesRef.current;
    const from = list.indexOf(d.file);
    let to = from;
    const middle = (i: number) => {
      const r = rows.current.get(keyOf(list[i]))?.getBoundingClientRect();
      return r ? r.top + r.height / 2 : 0;
    };
    while (to < list.length - 1 && d.y > middle(to + 1)) to++;
    while (to > 0 && d.y < middle(to - 1)) to--;
    if (to !== from) {
      onReorder(moved(list, from, to));
      return;
    }
    const natural = li.getBoundingClientRect().top - d.shift;
    d.shift = d.y - d.grab - natural;
    li.style.transform = `translateY(${d.shift}px)`;
  };
  // Tras cambiar de sitio, la fila está en su nuevo lugar: se vuelve a colocar bajo el puntero. Y el foco de ↑ o ↓,
  // si el botón ha quedado desactivado (primera o última), pasa al otro. Al quitar un archivo, va al ✕ del que ocupa su
  // sitio (o del anterior, si era el último), y no al <body>.
  useLayoutEffect(() => {
    if (drag.current) follow();
    const r = refocus.current;
    if (!r) return;
    refocus.current = null;
    const row = rows.current.get(r.key);
    if (r.dir === "remove") {
      row?.querySelector<HTMLButtonElement>("[data-remove]")?.focus();
      return;
    }
    const button = row?.querySelector<HTMLButtonElement>(`[data-move="${r.dir}"]`);
    (button && !button.disabled
      ? button
      : row?.querySelector<HTMLButtonElement>(`[data-move="${r.dir === "up" ? "down" : "up"}"]`)
    )?.focus();
  });

  const scrollTick = () => {
    const d = drag.current;
    if (!d) return;
    const edge = 72;
    const speed =
      d.y < edge
        ? -Math.ceil((edge - d.y) / 6)
        : d.y > window.innerHeight - edge
          ? Math.ceil((d.y - window.innerHeight + edge) / 6)
          : 0;
    if (speed) {
      // Sin el desplazamiento suave de la página: cada fotograma empezaría uno nuevo.
      window.scrollBy({ top: speed, behavior: "instant" });
      follow();
    }
    d.frame = requestAnimationFrame(scrollTick);
  };

  const grab = (e: ReactPointerEvent<HTMLElement>, file: File) => {
    if (disabled || !movable || (e.pointerType === "mouse" && e.button !== 0)) return;
    const key = keyOf(file);
    const li = rows.current.get(key);
    if (!li) return;
    e.preventDefault();
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // Sin captura, la fila sigue al puntero mientras esté encima del asa.
    }
    drag.current = {
      file,
      key,
      grab: e.clientY - li.getBoundingClientRect().top,
      y: e.clientY,
      shift: 0,
      frame: requestAnimationFrame(scrollTick),
    };
    setDragging(key);
  };
  const drop = () => {
    const d = drag.current;
    if (!d) return;
    cancelAnimationFrame(d.frame);
    const li = rows.current.get(d.key);
    if (li) li.style.transform = "";
    drag.current = null;
    setDragging(null);
    const list = filesRef.current;
    setAnnounce(t("movedTo", { name: d.file.name, position: list.indexOf(d.file) + 1, count: list.length }));
  };

  const step = (i: number, dir: "up" | "down") => {
    const to = dir === "up" ? i - 1 : i + 1;
    if (to < 0 || to >= files.length) return;
    refocus.current = { key: keyOf(files[i]), dir };
    onReorder(moved(files, i, to));
    setAnnounce(t("movedTo", { name: files[i].name, position: to + 1, count: files.length }));
  };

  const remove = (i: number) => {
    const neighbour = files[i + 1] ?? files[i - 1];
    if (neighbour) {
      refocus.current = { key: keyOf(neighbour), dir: "remove" };
      setAnnounce(t("removedFile", { name: files[i].name }));
    }
    onRemove(i);
  };

  const collator = new Intl.Collator(locale, { numeric: true, sensitivity: "base" });
  const byName = [...files].sort((a, b) => collator.compare(a.name, b.name));
  const sorted = byName.every((f, i) => f === files[i]);
  const total = files.reduce((sum, f) => sum + f.size, 0);

  return (
    <section aria-label={t("files")} className="file-list">
      <div className="file-list-head">
        <h2 className="font-semibold">{t("files")}</h2>
        {movable && (
          <span className="muted text-sm">
            {t("fileSummary", { count: files.length, size: formatSize(total, locale) })}
          </span>
        )}
        {movable && (
          <span className="file-list-tools">
            <button
              type="button"
              className="btn-secondary btn btn-sm"
              disabled={disabled || sorted}
              onClick={() => {
                onReorder(byName);
                setAnnounce(t("sortedByName"));
              }}
            >
              {t("sortByName")}
            </button>
            <button type="button" className="btn-secondary btn btn-sm" disabled={disabled} onClick={onClear}>
              {t("removeAll")}
            </button>
          </span>
        )}
      </div>
      <ol className="file-list-rows">
        {files.map((f, i) => {
          const key = keyOf(f);
          const thumb = thumbs.get(f);
          const ext = extOf(f.name);
          const meta = [
            formatSize(f.size, locale),
            thumb?.pages !== undefined ? t("pageCount", { count: thumb.pages }) : null,
            thumb?.width && thumb.height ? t("pixels", { width: thumb.width, height: thumb.height }) : null,
            thumb?.locked ? t("locked") : null,
          ].filter((part): part is string => Boolean(part));
          return (
            <li
              key={key}
              ref={(el) => {
                if (el) rows.current.set(key, el);
                else rows.current.delete(key);
              }}
              className="file-row card"
              data-dragging={dragging === key ? "" : undefined}
            >
              {movable && (
                // Solo con puntero: con el teclado (y el lector de pantalla) están ↑ y ↓.
                <span
                  className="file-row-handle"
                  aria-hidden="true"
                  title={t("dragToSort")}
                  data-disabled={disabled ? "" : undefined}
                  onPointerDown={(e) => grab(e, f)}
                  onPointerMove={(e) => {
                    if (drag.current) {
                      drag.current.y = e.clientY;
                      follow();
                    }
                  }}
                  onPointerUp={drop}
                  onPointerCancel={drop}
                  onLostPointerCapture={drop}
                >
                  <svg viewBox="0 0 10 16" width="10" height="16" fill="currentColor">
                    <circle cx="2.5" cy="3" r="1.4" />
                    <circle cx="7.5" cy="3" r="1.4" />
                    <circle cx="2.5" cy="8" r="1.4" />
                    <circle cx="7.5" cy="8" r="1.4" />
                    <circle cx="2.5" cy="13" r="1.4" />
                    <circle cx="7.5" cy="13" r="1.4" />
                  </svg>
                </span>
              )}
              <span className="file-row-thumb" aria-hidden="true" data-ext={ext}>
                {thumb?.url ? <img src={thumb.url} alt="" /> : <span>{ext.slice(0, 4).toUpperCase()}</span>}
              </span>
              <span className="file-row-info">
                {badge && <span className="file-row-badge">{badge(f, i)}</span>}
                {/* Si no cabe, se recorta el nombre y no la extensión. */}
                <span className="file-row-name" title={f.name}>
                  <span>{nameParts(f.name)[0]}</span>
                  <span>{nameParts(f.name)[1]}</span>
                </span>
                {/* Cada dato entero en su línea: en el móvil se partía «1600 × | 1200 px». */}
                <span className="muted text-sm">
                  {meta.map((part, j) => (
                    <span key={j}>
                      {j > 0 && " · "}
                      <span className="whitespace-nowrap">{part}</span>
                    </span>
                  ))}
                </span>
              </span>
              {extra?.(f, i)}
              <span className="file-row-actions">
                {movable && (
                  <>
                    <button
                      type="button"
                      className="btn-secondary btn btn-icon"
                      data-move="up"
                      disabled={disabled || i === 0}
                      onClick={() => step(i, "up")}
                      aria-label={`${t("moveUp")} ${f.name}`}
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      className="btn-secondary btn btn-icon"
                      data-move="down"
                      disabled={disabled || i === files.length - 1}
                      onClick={() => step(i, "down")}
                      aria-label={`${t("moveDown")} ${f.name}`}
                    >
                      ↓
                    </button>
                  </>
                )}
                <button
                  type="button"
                  className="btn-secondary btn btn-icon"
                  data-remove
                  disabled={disabled}
                  onClick={() => remove(i)}
                  aria-label={`${t("remove")} ${f.name}`}
                >
                  ✕
                </button>
              </span>
            </li>
          );
        })}
      </ol>
      <p className="sr-only" role="status">
        {announce}
      </p>
    </section>
  );
}
