"use client";

// Lo que dice la pestaña mientras dura una tarea (D-313). Una conversión larga (OCR, Docling, vídeo) se deja en segundo
// plano: el título lleva el porcentaje y, si termina sin que se esté mirando, «✓ Listo» hasta que se vuelve a la pestaña.
// Cerrar a medias pide confirmación: lo que se hace en el navegador se pierde y, cerrada la pestaña, la tarea del servidor
// ya no se recupera (se recuerda en sessionStorage, D-279).
import { useEffect, useRef } from "react";

const SEP = " · ";
/** Lo que dura menos que esto no cambia el título: una tarea rápida no hace parpadear la pestaña. */
export const TAB_DELAY_MS = 1000;

type Own = { base: string; shown: string };

/** El título sin lo que puso esta página; si otro lo ha cambiado (la página nueva, al navegar), ese es el bueno. */
function restore(own: { current: Own | null }): void {
  const mine = own.current;
  own.current = null;
  if (mine && document.title === mine.shown) document.title = mine.base;
}

function show(own: { current: Own | null }, prefix: string): void {
  const current = document.title;
  const base = own.current && current === own.current.shown ? own.current.base : current;
  const shown = `${prefix}${SEP}${base}`;
  own.current = { base, shown };
  if (current !== shown) document.title = shown;
}

/**
 * `progress`: mientras dura, delante del título (pasado `TAB_DELAY_MS`). `result`: el final, solo si la pestaña está en
 * segundo plano y hasta que se vuelve a ella. `null`: el título de la página.
 */
export function useTabStatus(status: { progress: string } | { result: string } | null): void {
  const own = useRef<Own | null>(null);
  const since = useRef(0);
  const progress = status && "progress" in status ? status.progress : null;
  const result = status && "result" in status ? status.result : null;

  useEffect(() => {
    if (progress === null) {
      since.current = 0;
      return;
    }
    since.current ||= Date.now();
    const wait = TAB_DELAY_MS - (Date.now() - since.current);
    if (wait <= 0) {
      show(own, progress);
      return;
    }
    const timer = window.setTimeout(() => show(own, progress), wait);
    return () => window.clearTimeout(timer);
  }, [progress]);

  useEffect(() => {
    if (progress !== null) return;
    if (result === null || document.visibilityState === "visible") {
      restore(own);
      return;
    }
    show(own, result);
    const seen = () => {
      if (document.visibilityState === "visible") restore(own);
    };
    document.addEventListener("visibilitychange", seen);
    return () => document.removeEventListener("visibilitychange", seen);
  }, [progress, result]);

  useEffect(() => () => restore(own), []);
}

/** Cerrar, recargar o salir de la web con una tarea a medias pide confirmación (el texto lo pone el navegador). */
export function useLeaveWarning(active: boolean): void {
  useEffect(() => {
    if (!active) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      // Chrome y Edge anteriores a la 119 solo preguntan con returnValue.
      e.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [active]);
}
