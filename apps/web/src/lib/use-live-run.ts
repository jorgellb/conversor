"use client";

// Rehacer una tarea del navegador con cada cambio de opciones para enseñarla antes de empezar (D-318, D-319). Espera a
// que se deje de tocar y no lanza otra mientras una sigue en marcha (una AVIF de 12 megapíxeles tarda segundos): al
// terminar, si algo ha cambiado entretanto, se rehace con lo último y lo de en medio se descarta.
import type { ToolResult } from "@conversor/client-tools";
import { useLocale } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { ClientToolError, runInBrowser } from "./client-runner";

const DEBOUNCE_MS = 450;

export interface LiveRun {
  /** El último resultado que salió bien (se queda aunque el siguiente falle, para enseñarlo atenuado). */
  result: ToolResult | null;
  busy: boolean;
  /** Código del último intento si falló; `null` si salió bien. */
  error: string | null;
}

/**
 * `inputs` tiene que ser estable entre renders (useMemo): cada array nuevo la rehace. `null`, sin tarea. Con
 * `keepAfterPause`, al reanudarse no se rehace si nada ha cambiado (lo enseñado no depende del worker: las imágenes).
 */
export function useLiveRun(
  slug: string,
  inputs: File[] | null,
  options: Record<string, unknown>,
  passwords: Record<string, string>,
  paused: boolean,
  keepAfterPause = false,
): LiveRun {
  const locale = useLocale();
  const optionsKey = JSON.stringify(options);
  const latest = useRef({ slug, inputs, options, passwords, locale, optionsKey });
  latest.current = { slug, inputs, options, passwords, locale, optionsKey };
  // Con qué salió el resultado que se enseña: al terminar la tarea de verdad («paused» vuelve a false) no se rehace lo
  // mismo, que en comprimir-imagen o una AVIF grande son segundos de CPU para enseñar lo que ya se ve. La vista previa de
  // un PDF sí se rehace: tiene el documento abierto en el worker, que pudo cambiarse si la tarea se cayó.
  const doneFor = useRef<typeof latest.current | null>(null);
  const flow = useRef({ running: false, again: false, alive: true });
  const [state, setState] = useState<LiveRun>({ result: null, busy: false, error: null });

  useEffect(() => {
    const f = flow.current;
    f.alive = true;
    return () => {
      f.alive = false;
    };
  }, []);

  useEffect(() => {
    if (!inputs?.length || paused) return;
    const done = doneFor.current;
    if (
      keepAfterPause &&
      done &&
      done.slug === slug &&
      done.inputs === inputs &&
      done.optionsKey === optionsKey &&
      done.passwords === passwords &&
      done.locale === locale
    )
      return;
    setState((s) => (s.busy ? s : { ...s, busy: true }));
    const timer = setTimeout(() => void kick(), DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // `kick` lee lo último de `latest`; las opciones van por su texto (el objeto es nuevo en cada render).
  }, [slug, inputs, optionsKey, passwords, locale, paused, keepAfterPause]);

  async function kick() {
    const f = flow.current;
    if (f.running) {
      f.again = true;
      return;
    }
    f.running = true;
    try {
      do {
        f.again = false;
        const now = latest.current;
        if (!now.inputs?.length) {
          if (f.alive) setState((s) => ({ ...s, busy: false }));
          break;
        }
        try {
          const result = await runInBrowser(
            now.slug,
            now.inputs,
            now.options,
            () => undefined,
            now.passwords,
            now.locale,
          );
          if (!f.again && f.alive) {
            doneFor.current = now;
            setState({ result, busy: false, error: null });
          }
        } catch (err) {
          const code = err instanceof ClientToolError ? err.code : "INTERNAL";
          doneFor.current = null;
          if (!f.alive || f.again) continue;
          // Cancelada porque se ha cancelado otra tarea (el worker se cambia): lo que se enseña sigue valiendo.
          if (code === "CANCELLED") setState((s) => ({ ...s, busy: false }));
          else setState((s) => ({ result: s.result, busy: false, error: code }));
        }
      } while (f.again && f.alive);
    } finally {
      f.running = false;
    }
  }

  return state;
}
