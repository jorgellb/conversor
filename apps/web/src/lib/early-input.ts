"use client";

import { useEffect, useLayoutEffect, useReducer, useSyncExternalStore } from "react";
import { flushSync } from "react-dom";

import { PRE_HYDRATION_KEY, type PreHydrationEdits } from "@/lib/pre-hydration";

// Lo que se escribe, marca o elige antes de que React enganche la página (D-283, D-293 y D-295): React no se entera, y a un
// textarea le devuelve su texto inicial. Hay dos fuentes: lo que apuntó el script del <body> (lib/pre-hydration.ts) y lo que
// el campo tiene distinto de como vino del servidor (lo que repone el navegador al recargar no avisa con ningún evento).
//
// Se entrega a React en cuanto engancha cada zona, en tres pasos:
// 1. En el mismo commit (efecto de layout) se anota qué hay que entregar, con su valor, y el textarea recupera su texto.
//    Cualquier render posterior devuelve los campos controlados al estado de React, que aún no sabe nada.
// 2. Nada más acabar esa tarea (microtarea: no cabe una tecla en medio) se obliga a React a pasar los efectos de montaje
//    pendientes, que son los que traen opciones recordadas y borradores: así lo hecho a mano va después y manda.
// 3. Se entrega campo a campo, con un render entre uno y otro: quien guarda con `{ ...valores, [campo]: v }` ve cada vez
//    los valores con el campo anterior ya puesto.
// Entregarlo más tarde (D-293 lo repetía a los 50 ms) pisaba lo que se siguiera escribiendo justo al hidratar.

type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
type Delivery = () => void;

const NOT_VALUES = new Set(["button", "submit", "reset", "image", "hidden"]);
const FIELDS = "input, textarea, select";
const POLL_MS = 50;
const WAIT_MS = 15000;

const done = new WeakSet<Element>();

/** Nodo ya activado por React: los de otra zona que aún no ha cargado los recogerá ella. */
const active = (el: Element) => Object.keys(el).some((k) => k.startsWith("__reactProps$"));

function recorded(): PreHydrationEdits | undefined {
  return (window as unknown as Record<string, PreHydrationEdits | undefined>)[PRE_HYDRATION_KEY];
}

function nativeSet(el: HTMLInputElement | HTMLTextAreaElement, value: string) {
  // El descriptor del prototipo se salta el que React pone en el nodo para saber qué valor ya conoce.
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")?.set?.call(el, value);
}

const fire = (el: Field, type: "input" | "change") => el.dispatchEvent(new Event(type, { bubbles: true }));

/** El valor de serie tal como lo deja el navegador: un color en minúsculas, un número dentro de su rango… */
function normalizedDefault(el: HTMLInputElement): string {
  const probe = document.createElement("input");
  for (const name of ["type", "min", "max", "step", "maxlength", "value"]) {
    const value = el.getAttribute(name);
    if (value !== null) probe.setAttribute(name, value);
  }
  return probe.value;
}

/**
 * Qué entregar de un campo ya enganchado; `null` si está como vino del servidor. Manda lo que el campo tiene ahora si es
 * distinto de lo que vino: React marca el nodo como suyo al empezar a hidratarlo, el script deja de apuntar desde entonces
 * y una tecla puede llegar antes del commit. Lo apuntado se usa si el campo ha vuelto a su valor de serie, y siempre en un
 * textarea, que React devuelve a su texto inicial al hidratarlo.
 */
function plan(el: Field, note: string | boolean | undefined): Delivery | null {
  if (el instanceof HTMLInputElement && el.type === "file") {
    return el.files?.length
      ? () => {
          if (el.files?.length) fire(el, "change");
        }
      : null;
  }
  if (el instanceof HTMLInputElement && (el.type === "checkbox" || el.type === "radio")) {
    const want = el.checked === el.defaultChecked && typeof note === "boolean" ? note : el.checked;
    // Marcar un botón de opción desmarca los demás de su grupo: basta con repetir el marcado.
    if (want === el.defaultChecked || (el.type === "radio" && !want)) return null;
    return () => {
      el.checked = !want;
      el.click();
    };
  }
  if (el instanceof HTMLSelectElement) {
    if (el.multiple) return null;
    const initial = Math.max(
      0,
      Array.from(el.options).findIndex((o) => o.defaultSelected),
    );
    if (el.selectedIndex === initial && typeof note === "string") el.value = note;
    const index = el.selectedIndex;
    if (index === initial) return null;
    return () => {
      el.selectedIndex = index;
      fire(el, "change");
    };
  }
  const untouched = (text: string) =>
    text === el.defaultValue || (el instanceof HTMLInputElement && text === normalizedDefault(el));
  // Al textarea React ya le ha quitado lo escrito: una tecla que llegue después cae sobre el texto inicial, y vale más lo apuntado.
  const text = typeof note === "string" && (el instanceof HTMLTextAreaElement || untouched(el.value)) ? note : el.value;
  if (untouched(text)) return null;
  if (el.value !== text) nativeSet(el, text);
  return () => {
    // React solo avisa (onChange) si el valor difiere del que tiene apuntado: se le hace apuntar otro con el setter del
    // propio nodo (el suyo) y se pone el bueno con el del prototipo, que no lo apunta.
    el.value = text === "" ? " " : "";
    nativeSet(el, text);
    fire(el, "input");
  };
}

const queue: Delivery[] = [];
let scheduled = false;
/** Render sin efecto de un componente sin hijos (el de `useEarlyInputWatch`), para adelantar los efectos pendientes. */
let idleRender: (() => void) | null = null;

/** Anota lo que hay que entregar de los campos ya enganchados y lo entrega al acabar la tarea en curso. */
function deliverEarlyInput(): void {
  const edits = recorded()?.edits;
  for (const el of document.querySelectorAll<Field>(FIELDS)) {
    if (done.has(el) || !active(el)) continue;
    done.add(el);
    const note = edits?.get(el);
    edits?.delete(el);
    if (el instanceof HTMLInputElement && NOT_VALUES.has(el.type)) continue;
    const delivery = plan(el, note);
    if (delivery) queue.push(delivery);
  }
  if (!queue.length || scheduled) return;
  scheduled = true;
  queueMicrotask(() => {
    scheduled = false;
    // React pasa los efectos pendientes antes de empezar cualquier render: este, que no cambia nada, los adelanta.
    flushSync(() => idleRender?.());
    for (const delivery of queue.splice(0)) {
      delivery();
      flushSync(() => {});
    }
  });
}

const useBrowserLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

const count = (n: number) => n + 1;

/** En la raíz de cada zona con campos que llegan pintados del servidor. */
export function useEarlyInput(): void {
  useBrowserLayoutEffect(() => deliverEarlyInput(), []);
}

/**
 * Una vez, en la raíz de la página: entrega lo de los campos que se enganchan con ella y vigila los que se enganchen después
 * fuera de una zona (como mucho 15 s).
 */
export function useEarlyInputWatch(): void {
  const [, render] = useReducer(count, 0);
  useBrowserLayoutEffect(() => {
    idleRender = render;
    deliverEarlyInput();
    const started = Date.now();
    let timer = 0;
    const tick = () => {
      deliverEarlyInput();
      const waiting = Array.from(document.querySelectorAll<Field>(FIELDS)).some(
        (el) => !active(el) && !(el instanceof HTMLInputElement && NOT_VALUES.has(el.type)),
      );
      if (waiting && Date.now() - started < WAIT_MS) timer = window.setTimeout(tick, POLL_MS);
      // Ya no queda nada por enganchar: el script del <body> deja de escuchar.
      else if (!waiting) recorded()?.stop();
    };
    timer = window.setTimeout(tick, POLL_MS);
    return () => {
      idleRender = null;
      window.clearTimeout(timer);
    };
  }, [render]);
}

const never = () => () => {};

/** Falso en el servidor y hasta que React activa la zona. */
export function useHydrated(): boolean {
  return useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
}
