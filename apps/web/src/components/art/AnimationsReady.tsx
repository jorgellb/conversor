"use client";
// Al hidratar la página (D-265, D-293 y D-295):
// 1. Lo que se hace en un formulario antes de que React lo haya enganchado (un móvil lento, o alguien muy rápido) no se
//    pierde: archivos elegidos, texto escrito o pegado, opciones elegidas y casillas marcadas se entregan a React en cuanto
//    engancha cada campo (lib/early-input.ts).
// 2. Las ilustraciones animadas arrancan después (`<html class="animado">`): las animaciones de SVG se calculan en el hilo
//    principal en cada fotograma y no deben competir con la hidratación.
import { useEffect } from "react";

import { useEarlyInputWatch } from "@/lib/early-input";

export function AnimationsReady() {
  useEarlyInputWatch();
  useEffect(() => {
    const start = () => document.documentElement.classList.add("animado");
    const idle = (window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number })
      .requestIdleCallback;
    if (idle) idle(start, { timeout: 1500 });
    else setTimeout(start, 300);
  }, []);
  return null;
}
