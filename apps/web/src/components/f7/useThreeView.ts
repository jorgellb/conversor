"use client";
// Lienzo de three.js con órbita para los visores (D-257), cargado bajo demanda. La página trae solo el caparazón (botón,
// zona para soltar, controles y el recuadro vacío del lienzo); three.js llega con `import()` cuando el visor lo pide con
// `start()`, al elegir un modelo, y el lienzo se monta entonces dentro del mismo recuadro, sin mover nada. Antes se
// cargaba al abrir la página: unos 170 KB comprimidos y una tarea larga de casi 200 ms en un móvil, sin modelo aún.
import { useCallback, useEffect, useRef, useState } from "react";

import type { ThreeView } from "./three-runtime";

export type { ThreeView };

type Runtime = typeof import("./three-runtime");
let runtime: Promise<Runtime> | null = null;

/**
 * Empieza a descargar three.js sin crear el lienzo: al acercar el puntero o el foco a «Abrir», o al arrastrar un archivo,
 * para que el modelo se vea antes. Un fallo de red no se queda guardado: el siguiente intento lo vuelve a pedir.
 */
export function preloadThree(): Promise<Runtime> {
  runtime ??= import("./three-runtime").catch((err: unknown) => {
    runtime = null;
    throw err;
  });
  return runtime;
}

/**
 * `label` nombra el lienzo: es él quien recibe el foco (flechas para desplazar la vista, D-260), y un lector de
 * pantalla anunciaba un lienzo sin nombre dentro de la imagen con nombre que lo envolvía.
 *
 * `failed`: el navegador no da WebGL. `offline`: no se ha podido descargar three.js; `start()` lo vuelve a intentar.
 */
export function useThreeView(label: string): {
  mountRef: React.RefObject<HTMLDivElement | null>;
  view: ThreeView | null;
  failed: boolean;
  offline: boolean;
  start: () => void;
} {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [view, setView] = useState<ThreeView | null>(null);
  const [failed, setFailed] = useState(false);
  const [offline, setOffline] = useState(false);
  // Cuántas veces se ha pedido el lienzo: 0 mientras no haga falta; sube de nuevo solo tras un fallo de red.
  const [attempt, setAttempt] = useState(0);
  const pending = useRef(false);

  const start = useCallback(() => {
    if (pending.current) return;
    pending.current = true;
    setOffline(false);
    setAttempt((n) => n + 1);
  }, []);

  useEffect(() => {
    const mount = mountRef.current;
    if (!attempt || !mount) return;
    let cancelled = false;
    let dispose: (() => void) | undefined;
    preloadThree().then(
      ({ createThreeView }) => {
        if (cancelled) return;
        const created = createThreeView(mount);
        if (!created) {
          setFailed(true);
          return;
        }
        dispose = created.dispose;
        setView(created.view);
      },
      () => {
        if (cancelled) return;
        pending.current = false;
        setOffline(true);
      },
    );
    return () => {
      cancelled = true;
      dispose?.();
      setView(null);
    };
  }, [attempt]);

  useEffect(() => {
    const canvas = view?.renderer.domElement;
    if (!canvas) return;
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", label);
  }, [view, label]);

  return { mountRef, view, failed, offline, start };
}
