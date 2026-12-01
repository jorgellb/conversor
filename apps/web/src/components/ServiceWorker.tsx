"use client";

import { useEffect } from "react";

/** PWA instalable (8.3): el service worker guarda los recursos de las herramientas de navegador. */
export function ServiceWorker({ nonce }: { nonce?: string }) {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production" || !("serviceWorker" in navigator)) return;
    // Cuando la página ya ha cargado: instalarlo no compite con ella (D-287).
    const register = () => navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => undefined);
    if (document.readyState === "complete") {
      void register();
      return;
    }
    window.addEventListener("load", register, { once: true });
    return () => window.removeEventListener("load", register);
  }, []);
  void nonce;
  return null;
}
