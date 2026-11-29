// Buscador de herramientas (D-277): por palabras y con sinónimos, no por el texto literal.
export function norm(s: string): string {
  return s.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
}

const STOP = new Set(["a", "al", "de", "del", "en", "el", "la", "los", "las", "un", "una", "para", "por", "con", "y", "o", "mi", "mis", "como",
  "pasar", "convertir", "cambiar", "hacer", "quiero", "to", "the", "my", "an", "in", "of", "for", "from", "and", "how", "convert", "change", "make"]);
/** Lo que escribe la gente → lo que dice el catálogo, en los dos idiomas. */
const SYNONYMS: Record<string, string[]> = {
  juntar: ["unir"], combinar: ["unir"], fusionar: ["unir"], merge: ["unir", "merge"], combine: ["merge"], join: ["merge"],
  separar: ["dividir"], partir: ["dividir"], trocear: ["dividir"], split: ["dividir", "split"],
  reducir: ["comprimir"], achicar: ["comprimir"], shrink: ["compress"], reduce: ["compress"],
  foto: ["imagen", "jpg"], fotos: ["imagen", "jpg"], imagenes: ["imagen"], photo: ["image", "jpg"], photos: ["image", "jpg"], picture: ["image"],
  documento: ["word", "pdf"], hoja: ["excel"], presentacion: ["powerpoint", "ppt"], cancion: ["audio", "mp3"], musica: ["audio", "mp3"],
  borrar: ["eliminar", "quitar"], quitar: ["eliminar"], remove: ["delete"], rotar: ["girar"], voltear: ["girar"], rotate: ["rotate"],
  clave: ["contrasena"], password: ["password", "unlock", "protect"], abrir: ["desbloquear"], traducir: ["traducir"], escanear: ["escaner", "ocr"],
  texto: ["txt", "ocr"], jpeg: ["jpg"], tiff: ["tif"], iphone: ["heic"],
};

export interface Searchable { name: string; slug: string; summary: string; extra?: string }

function words(query: string): string[] {
  const all = norm(query).split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const useful = all.filter((w) => !STOP.has(w));
  return useful.length ? useful : all;
}

/** 0 si no encaja; cuanto mayor, mejor. Todas las palabras (o un sinónimo de cada una) tienen que aparecer. */
export function matchScore(query: string, tool: Searchable): number {
  const q = norm(query.trim());
  if (!q) return 0;
  const name = norm(tool.name);
  const slug = norm(tool.slug);
  if (name.startsWith(q) || slug.startsWith(q)) return 1000;
  const body = norm(`${tool.summary} ${tool.extra ?? ""}`);
  const nameWords = `${name} ${slug.replaceAll("-", " ")}`.split(/[^\p{L}\p{N}]+/u);
  let score = name.includes(q) ? 500 : 0;
  for (const word of words(query)) {
    let best = 0;
    for (const option of [word, ...(SYNONYMS[word] ?? [])]) {
      const weight = option === word ? 1 : 0.8;
      if (nameWords.includes(option)) best = Math.max(best, 100 * weight);
      else if (option.length > 1 && nameWords.some((w) => w.startsWith(option))) best = Math.max(best, 70 * weight);
      else if (option.length > 2 && `${name} ${slug}`.includes(option)) best = Math.max(best, 50 * weight);
      else if (option.length > 2 && body.includes(option)) best = Math.max(best, 20 * weight);
    }
    if (!best) return 0;
    score += best;
  }
  // «pdf a word» no es «word a pdf»: gana la que lleva las palabras en el mismo orden.
  const places = words(query).map((w) => nameWords.indexOf(w)).filter((i) => i >= 0);
  if (places.length > 1 && places.every((x, i) => i === 0 || x > places[i - 1])) score += 60;
  return score;
}
