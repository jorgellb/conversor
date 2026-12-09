// Orígenes de archivo además del propio equipo (8.2.4 y D-298). Google Drive, Dropbox y OneDrive: solo con su flag y sus
// claves públicas; ninguna credencial pasa por el servidor. El enlace externo lo descarga la API (`/v1/import/url`).
export interface CloudConfig {
  gdrive: { clientId: string; apiKey: string } | null;
  dropbox: { appKey: string } | null;
  onedrive: { clientId: string } | null;
  importUrl: boolean;
}

/** Lo que la página pinta desde el servidor (qué botones hay), sin ninguna clave. */
export interface FileSourcesAvailable {
  gdrive: boolean;
  dropbox: boolean;
  onedrive: boolean;
  link: boolean;
}

function on(name: string, fallback = false): boolean {
  const value = (process.env[name] ?? "").toLowerCase();
  if (!value) return fallback;
  return ["1", "true", "yes", "si", "sí", "on"].includes(value);
}

export function cloudConfig(): CloudConfig {
  const clientId = process.env.GOOGLE_PICKER_CLIENT_ID ?? "";
  const apiKey = process.env.GOOGLE_PICKER_API_KEY ?? "";
  const appKey = process.env.DROPBOX_APP_KEY ?? "";
  const onedriveId = process.env.ONEDRIVE_CLIENT_ID ?? "";
  return {
    gdrive: on("GDRIVE_ENABLED") && clientId && apiKey ? { clientId, apiKey } : null,
    dropbox: on("DROPBOX_ENABLED") && appKey ? { appKey } : null,
    onedrive: on("ONEDRIVE_ENABLED") && onedriveId ? { clientId: onedriveId } : null,
    // Encendido salvo que se apague, como en la API (IMPORT_URL_ENABLED).
    importUrl: on("IMPORT_URL_ENABLED", true),
  };
}

export function fileSources(): FileSourcesAvailable {
  const cloud = cloudConfig();
  return {
    gdrive: Boolean(cloud.gdrive),
    dropbox: Boolean(cloud.dropbox),
    onedrive: Boolean(cloud.onedrive),
    link: cloud.importUrl,
  };
}

/** Orígenes que la CSP añade cuando cada servicio está activo. */
export const CLOUD_CSP = {
  gdrive: {
    script: ["https://accounts.google.com", "https://apis.google.com"],
    connect: ["https://www.googleapis.com", "https://content.googleapis.com"],
    frame: ["https://accounts.google.com", "https://docs.google.com", "https://content.googleapis.com"],
  },
  dropbox: {
    script: ["https://www.dropbox.com"],
    connect: ["https://dl.dropboxusercontent.com"],
    frame: ["https://www.dropbox.com"],
  },
  // El selector de OneDrive se abre en una ventana aparte; el archivo elegido llega con una dirección de descarga ya
  // firmada, en un servidor de Microsoft que cambia según la cuenta (personal o de empresa). Si la CSP no deja leerla
  // desde el navegador, se descarga por la API como cualquier enlace.
  onedrive: {
    script: ["https://js.live.net"],
    connect: ["https://*.1drv.com", "https://*.sharepoint.com", "https://*.microsoftpersonalcontent.com"],
    frame: [],
  },
} as const;
