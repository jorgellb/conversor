"use client";

import { useEffect, useLayoutEffect, useSyncExternalStore } from "react";

// Lo que se escribe, marca o elige antes de que la página cargue su JavaScript (D-283): React no se entera y lo pierde o lo
// borra. Al activarse cada zona se recoge y se entrega como si se acabara de escribir.

type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;

const done = new WeakSet<Element>();

/** Nodo ya activado por React: los de otra zona que aún no ha cargado los recogerá ella. */
const active = (el: Element) => Object.keys(el).some((k) => k.startsWith("__reactProps$"));

function nativeSet(el: Field, key: "value" | "checked", value: unknown) {
  // El descriptor del prototipo se salta el que React pone en el nodo para saber qué valor ya conoce.
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), key)?.set?.call(el, value);
}

export function deliverEarlyInput(root: ParentNode = document): void {
  for (const el of root.querySelectorAll<Field>("input, textarea, select")) {
    if (done.has(el) || !active(el)) continue;
    done.add(el);
    if (el instanceof HTMLSelectElement) {
      const initial = [...el.options].findIndex((o) => o.defaultSelected);
      if (!el.multiple && el.selectedIndex !== Math.max(0, initial)) el.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (el instanceof HTMLInputElement && el.type === "file") {
      if (el.files?.length) el.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (el instanceof HTMLInputElement && (el.type === "checkbox" || el.type === "radio")) {
      if (el.checked !== el.defaultChecked && (el.type === "checkbox" || el.checked)) {
        el.checked = !el.checked;
        el.click();
      }
    } else if (el.value !== el.defaultValue) {
      const typed = el.value;
      el.value = el.defaultValue;
      nativeSet(el, "value", typed);
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }
}

const useBrowserLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

/** En la raíz de cada zona con campos que llegan pintados del servidor. Va antes de los efectos que cambian su estado. */
export function useEarlyInput(): void {
  useBrowserLayoutEffect(() => deliverEarlyInput(), []);
}

const never = () => () => {};

/** Falso en el servidor y hasta que React activa la zona. */
export function useHydrated(): boolean {
  return useSyncExternalStore(never, () => true, () => false);
}
