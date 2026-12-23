"use client";

import type { ComponentType } from "react";

/** Espera a que vuelva la red, o un momento si no se sabe que falte. */
function networkBack(ms = 2000): Promise<void> {
  return new Promise((resolve) => {
    if (typeof navigator === "undefined" || navigator.onLine !== false) {
      setTimeout(resolve, ms);
      return;
    }
    window.addEventListener("online", () => resolve(), { once: true });
  });
}

/**
 * Un extra que se carga al mostrarse (D-287). Si su código no llega —la red falla al llegar el resultado, o la pestaña es de
 * antes de un despliegue— se reintenta y, si no, la página sigue sin él (o con `instead`): antes desaparecía entera, con el
 * resultado dentro.
 */
export async function optional<P>(
  load: () => Promise<ComponentType<P>>,
  instead: ComponentType<P> = () => null,
): Promise<ComponentType<P>> {
  try {
    return await load();
  } catch {
    await networkBack();
    return load().catch(() => instead);
  }
}
