"use client";

// Qué orígenes de archivo hay además del propio equipo (D-298): lo decide el servidor con sus flags y claves, la página
// lo pone una vez y cada fila «También desde» (FileSources) lo lee de aquí, esté en la herramienta que esté.
import { createContext, useContext, type ReactNode } from "react";

import type { FileSourcesAvailable } from "@/lib/cloud-config";

const Available = createContext<FileSourcesAvailable>({ gdrive: false, dropbox: false, onedrive: false, link: false });

export function FileSourcesProvider({ available, children }: { available: FileSourcesAvailable; children: ReactNode }) {
  return <Available value={available}>{children}</Available>;
}

export function useFileSources(): FileSourcesAvailable {
  return useContext(Available);
}
