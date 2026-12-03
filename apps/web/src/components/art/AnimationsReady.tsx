"use client";
// Al hidratar la página (D-265 y D-293):
// 1. Lo que se hace en un formulario antes de que React lo haya enganchado (un móvil lento, o alguien muy rápido) no se
//    pierde: archivos elegidos, texto escrito o pegado, opciones elegidas y casillas marcadas se guardan y se repiten en
//    cuanto React engancha el campo, como si se hubieran hecho entonces. Sin esto, React 19 devuelve un textarea a su
//    texto inicial al hidratarlo, y en los demás campos lo hecho se ve pero el estado no se entera (se usaba el valor de serie).
// 2. Las ilustraciones animadas arrancan después (`<html class="animado">`): las animaciones de SVG se calculan en el hilo
//    principal en cada fotograma y no deben competir con la hidratación.
import { useEffect } from "react";

import { PRE_HYDRATION_KEY, type PreHydrationEdits } from "@/lib/pre-hydration";

type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

const NOT_VALUES = new Set(["button", "submit", "reset", "image", "hidden"]);
const WAIT_MS = 15000;

const hydrated = (el: Element) => Object.keys(el).some((k) => k.startsWith("__reactProps"));

function isField(el: EventTarget | null): el is Field {
  return el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement || (el instanceof HTMLInputElement && !NOT_VALUES.has(el.type));
}

const isToggle = (el: Field): el is HTMLInputElement => el instanceof HTMLInputElement && (el.type === "checkbox" || el.type === "radio");

/** Cambiado respecto a como vino del servidor. */
function isDirty(el: Field): boolean {
  if (el instanceof HTMLInputElement && el.type === "file") return !!el.files?.length;
  if (isToggle(el)) return el.checked !== el.defaultChecked;
  if (el instanceof HTMLSelectElement) return Array.from(el.options).some((o) => o.selected !== o.defaultSelected);
  return el.value !== el.defaultValue;
}

/**
 * Repite el cambio sobre el campo ya enganchado. React solo avisa (onChange) si el valor difiere del que tiene apuntado, y al
 * hidratar apunta el que ve: primero se le hace apuntar otro con el setter del propio elemento (el suyo) y luego se pone el
 * bueno con el del prototipo, que no lo apunta.
 */
function apply(el: Field, value: string | boolean): void {
  if (el instanceof HTMLInputElement && el.type === "file") {
    if (el.files?.length) el.dispatchEvent(new Event("change", { bubbles: true }));
  } else if (isToggle(el)) {
    if (el.type === "radio" && !value) return; // lo lleva el botón marcado del grupo
    el.checked = !value;
    el.click();
  } else if (el instanceof HTMLSelectElement) {
    el.value = value as string;
    el.dispatchEvent(new Event("change", { bubbles: true }));
  } else {
    const text = value as string;
    el.value = text === "" ? " " : "";
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value")?.set?.call(el, text);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }
}

export function AnimationsReady() {
  useEffect(() => {
    // La herramienta va en su propio Suspense y se hidrata después del resto: lo que se haga en sus campos mientras tanto
    // se guarda y se repite en cuanto React los engancha (como mucho 15 s).
    const pending = new Map<Field, string | boolean>();
    const replay = (el: Field) => {
      const started = Date.now();
      const tick = () => {
        if (!el.isConnected || !pending.has(el)) return void pending.delete(el);
        if (hydrated(el)) {
          const value = pending.get(el)!;
          pending.delete(el);
          apply(el, value);
        } else if (Date.now() - started < WAIT_MS) setTimeout(tick, 50);
        else pending.delete(el);
      };
      setTimeout(tick, 50);
    };
    const remember = (el: Field) => {
      const first = !pending.has(el);
      pending.set(el, isToggle(el) ? el.checked : el.value);
      if (first) replay(el);
    };
    const onEdit = (event: Event) => {
      const el = event.target;
      if (!isField(el) || hydrated(el)) return;
      // Marcar un botón de opción desmarca los demás de su grupo: basta con repetir el marcado.
      if (el instanceof HTMLInputElement && el.type === "radio" && !el.checked) return;
      remember(el);
    };
    document.addEventListener("input", onEdit, true);
    document.addEventListener("change", onEdit, true);
    // Lo que apuntó el script del <body> antes de que hubiera React (lib/pre-hydration.ts). Se repite aunque el campo ya
    // esté enganchado: al engancharlo, React puede haberlo devuelto a su valor inicial.
    const holder = window as unknown as Record<string, PreHydrationEdits | undefined>;
    const early = holder[PRE_HYDRATION_KEY];
    if (early) {
      early.stop();
      delete holder[PRE_HYDRATION_KEY];
      for (const [el, value] of early.edits) {
        if (!isField(el) || pending.has(el)) continue;
        pending.set(el, value);
        replay(el);
      }
    }
    // Lo hecho antes de que este mismo componente se enganchara.
    for (const el of Array.from(document.querySelectorAll<Field>("input, textarea, select"))) {
      if (isField(el) && !hydrated(el) && isDirty(el) && !(isToggle(el) && el.type === "radio" && !el.checked)) remember(el);
    }
    const start = () => document.documentElement.classList.add("animado");
    const idle = (window as Window & { requestIdleCallback?: (cb: () => void, o?: { timeout: number }) => number }).requestIdleCallback;
    if (idle) idle(start, { timeout: 1500 });
    else setTimeout(start, 300);
    return () => {
      document.removeEventListener("input", onEdit, true);
      document.removeEventListener("change", onEdit, true);
    };
  }, []);
  return null;
}
