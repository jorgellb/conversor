// Qué resultados se pueden ver en la página antes de bajarlos (D-314). Aparte del componente, que se carga solo al
// terminar: ToolRunner decide con esto cuáles enseña sin cargarlo antes.

export type PreviewKind = "pdf" | "image" | "audio" | "video" | "text";

/** Formatos que cualquier navegador pinta en un `<img>` (TIFF y HEIC no). */
const IMAGE = new Set(["png", "jpg", "jpeg", "gif", "webp", "avif", "bmp", "ico", "svg"]);
/** Tipo con el que se pregunta al navegador si sabe reproducirlo. */
export const MEDIA_TYPES: Record<string, string> = {
  mp3: "audio/mpeg", wav: "audio/wav", ogg: "audio/ogg", oga: "audio/ogg", opus: 'audio/ogg; codecs="opus"', m4a: "audio/mp4",
  aac: "audio/aac", flac: "audio/flac", weba: "audio/webm",
  mp4: "video/mp4", m4v: "video/mp4", webm: "video/webm", ogv: "video/ogg", mov: "video/quicktime",
};
const TEXT = new Set(["txt", "csv", "tsv", "md", "srt", "vtt", "json", "log"]);

/** Con varios archivos de salida, solo los primeros: los demás bajan en el ZIP o uno a uno. */
export const MAX_PREVIEWS = 4;

export function previewKind(name: string): PreviewKind | null {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  if (ext === "pdf") return "pdf";
  if (IMAGE.has(ext)) return "image";
  const media = MEDIA_TYPES[ext];
  if (media) return media.startsWith("audio/") ? "audio" : "video";
  if (TEXT.has(ext)) return "text";
  return null;
}
