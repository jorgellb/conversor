"use client";

import { useEffect, useRef } from "react";

/**
 * Diálogo modal de verdad para los que se montan solo mientras están abiertos (firma, cámara): el `<dialog>` se abre
 * con `showModal()`, así que el resto de la página queda inerte (el tabulador no se escapa detrás), Esc llama a
 * `onClose` y, al desmontarse, el foco vuelve al botón que lo abrió. Antes eran un `<div role="dialog">`: el foco se
 * quedaba en la barra de herramientas, detrás del velo, y Esc no hacía nada.
 */
export function useModalDialog(onClose: () => void) {
  const ref = useRef<HTMLDialogElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (!dialog.open) dialog.showModal();
    const onCancel = (e: Event) => {
      // El navegador lo cerraría por su cuenta; quien lo monta decide (desmontarlo o no).
      e.preventDefault();
      close.current();
    };
    dialog.addEventListener("cancel", onCancel);
    return () => {
      dialog.removeEventListener("cancel", onCancel);
      if (dialog.open) dialog.close();
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
  }, []);
  return ref;
}

/** Clases del `<dialog>` modal: centrado, con margen en el móvil, desplazable si no cabe y con el velo de antes. */
export const MODAL_DIALOG_CLASS =
  "card m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] overflow-y-auto p-4 text-[color:var(--fg)] backdrop:bg-black/50";
