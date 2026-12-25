// Buscador de herramientas (D-277): por palabras y con sinónimos, no por el texto literal.
export function norm(s: string): string {
  return s
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

const STOP = new Set([
  "a",
  "al",
  "de",
  "del",
  "en",
  "el",
  "la",
  "los",
  "las",
  "un",
  "una",
  "para",
  "por",
  "con",
  "y",
  "o",
  "mi",
  "mis",
  "como",
  "pasar",
  "convertir",
  "cambiar",
  "hacer",
  "quiero",
  "to",
  "the",
  "my",
  "an",
  "in",
  "of",
  "for",
  "from",
  "and",
  "how",
  "convert",
  "change",
  "make",
  "que",
  "se",
  "me",
  "su",
  "varios",
  "varias",
  "with",
  "your",
  "several",
]);
/** Lo que escribe la gente → lo que dice el catálogo, en los dos idiomas. */
const SYNONYMS: Record<string, string[]> = {
  juntar: ["unir"],
  combinar: ["unir"],
  fusionar: ["unir"],
  merge: ["unir", "merge"],
  combine: ["merge"],
  join: ["merge"],
  separar: ["dividir"],
  partir: ["dividir"],
  trocear: ["dividir"],
  split: ["dividir", "split"],
  reducir: ["comprimir"],
  achicar: ["comprimir"],
  shrink: ["compress"],
  reduce: ["compress"],
  foto: ["imagen", "jpg"],
  fotos: ["imagen", "jpg"],
  imagenes: ["imagen"],
  photo: ["image", "jpg"],
  photos: ["image", "jpg"],
  picture: ["image"],
  documento: ["word", "pdf"],
  hoja: ["excel"],
  presentacion: ["powerpoint", "ppt"],
  cancion: ["audio", "mp3"],
  musica: ["audio", "mp3"],
  // «Censurar PDF» se llamaba «Redactar PDF», del inglés «redact»; «redactar» es también escribir.
  redactar: ["censurar", "escribir"],
  redact: ["censurar"],
  tachar: ["censurar", "anotar"],
  tapar: ["censurar"],
  ocultar: ["censurar"],
  anonimizar: ["censurar"],
  borrar: ["eliminar", "quitar"],
  quitar: ["eliminar"],
  remove: ["delete"],
  rotar: ["girar"],
  voltear: ["girar"],
  rotate: ["rotate"],
  clave: ["contrasena"],
  password: ["password", "unlock", "protect"],
  abrir: ["desbloquear"],
  traducir: ["traducir"],
  escanear: ["escaner", "ocr"],
  texto: ["txt", "ocr"],
  jpeg: ["jpg"],
  tiff: ["tif"],
  iphone: ["heic"],
};

export interface Searchable {
  name: string;
  slug: string;
  summary: string;
  extra?: string;
  /** Cómo la pide la gente con otras palabras: frases separadas por «|» (D-446, `search-words.ts`). */
  said?: string;
}

/** Sin la marca del plural: «hojas» encuentra «hoja» y «pdfs», «pdf». */
const single = (w: string) => (w.length > 3 ? w.replace(/(?<=[^aeiou\d]e)s$|(?<=[^s])s$/, "") : w);
const split = (s: string) => s.split(/[^\p{L}\p{N}]+/u).filter(Boolean);

function words(query: string): string[] {
  const all = norm(query)
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean);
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
  const nameWords = split(`${name} ${slug}`);
  const singles = new Set(nameWords.map(single));
  const phrases = norm(tool.said ?? "")
    .split("|")
    .map((phrase) => split(phrase).map(single));
  const said = phrases.flat();
  let score = name.includes(q) ? 500 : 0;
  // Una frase entera, tal como la dice la gente: «sacar páginas de un pdf», «poner contraseña», «hacer gif».
  const asked = new Set(split(norm(query)).map(single));
  const whole = phrases.filter((phrase) => phrase.length && phrase.every((w) => asked.has(w)));
  if (whole.length) score += 40 + 40 * Math.max(...whole.map((phrase) => phrase.filter((w) => !STOP.has(w)).length));
  for (const word of words(query)) {
    let best = 0;
    for (const option of [word, ...(SYNONYMS[word] ?? [])]) {
      const weight = option === word ? 1 : 0.8;
      if (singles.has(single(option))) best = Math.max(best, 100 * weight);
      else if (option === word && said.includes(single(word))) best = Math.max(best, 60);
      else if (option.length > 1 && nameWords.some((w) => w.startsWith(option))) best = Math.max(best, 70 * weight);
      else if (option.length > 2 && `${name} ${slug}`.includes(option)) best = Math.max(best, 50 * weight);
      else if (option.length > 2 && body.includes(option)) best = Math.max(best, 20 * weight);
      else if (option === word && word.length > 3 && said.some((w) => w.startsWith(word))) best = Math.max(best, 20);
    }
    if (!best) return 0;
    score += best;
  }
  // «pdf a word» no es «word a pdf»: gana la que lleva las palabras en el mismo orden.
  const places = words(query)
    .map((w) => nameWords.indexOf(w))
    .filter((i) => i >= 0);
  if (places.length > 1 && places.every((x, i) => i === 0 || x > places[i - 1])) score += 60;
  return score;
}

// Relleno habitual de las direcciones que no dice qué herramienta es.
const FILLER = new Set([
  "gratis",
  "gratuito",
  "gratuita",
  "online",
  "linea",
  "free",
  "web",
  "herramienta",
  "herramientas",
  "tool",
  "tools",
  "html",
  "htm",
  "php",
  "asp",
  "aspx",
  "index",
  "es",
  "en",
]);

/** Distancia de edición, cortada en `max` + 1 (para corregir erratas de una o dos letras). Dos letras cambiadas de sitio
 * («wrod», «unri») cuentan como una errata, no como dos (D-312): es la más habitual al escribir deprisa. */
function distance(a: string, b: string, max: number): number {
  if (Math.abs(a.length - b.length) > max) return max + 1;
  let before: number[] = [];
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    const row = [i];
    for (let j = 1; j <= b.length; j += 1) {
      row[j] = Math.min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1])
        row[j] = Math.min(row[j], before[j - 2] + 1);
    }
    // Una fila puede bajar desde la de dos atrás (el cambio de sitio): solo se corta si las dos últimas se pasan.
    if (Math.min(...row) > max && Math.min(...prev) > max) return max + 1;
    before = prev;
    prev = row;
  }
  return prev[b.length];
}

/** Las palabras del catálogo (nombres, direcciones y extras), para corregir erratas contra ellas. */
export function vocabulary(tools: Searchable[]): Set<string> {
  return new Set(
    tools
      .flatMap((tool) =>
        norm(`${tool.name} ${tool.slug} ${tool.extra ?? ""} ${tool.said ?? ""}`).split(/[^\p{L}\p{N}]+/u),
      )
      .filter((w) => w.length > 1),
  );
}

/** Cada palabra que no está en el catálogo, cambiada por la más parecida que sí está (una letra de diferencia en las
 * cortas, dos en las largas). Las de menos de cuatro letras y los sinónimos se dejan como están. */
export function correctWords(raw: string[], vocab: Set<string>): string[] {
  return raw.map((word) => {
    if (vocab.has(word) || SYNONYMS[word] || STOP.has(word) || word.length < 4) return word;
    const max = word.length < 7 ? 1 : 2;
    let best: string | null = null;
    let bestDistance = max + 1;
    for (const candidate of vocab) {
      const d = distance(word, candidate, max);
      if (d < bestDistance) [best, bestDistance] = [candidate, d];
    }
    return best ?? word;
  });
}

/**
 * Lo que enseña un buscador: las herramientas que encajan con todas las palabras, de más a menos. Si ninguna encaja y
 * alguna palabra tiene una errata, las de la búsqueda corregida, con la corrección para decirla (D-312).
 */
export function findTools<T extends Searchable>(
  query: string,
  tools: T[],
  limit = 12,
  vocab?: Set<string>,
): { tools: T[]; corrected: string | null } {
  const rank = (q: string) =>
    tools
      .map((tool) => ({ tool, s: matchScore(q, tool) }))
      .filter((x) => x.s > 0)
      .sort((a, b) => b.s - a.s)
      .slice(0, limit)
      .map((x) => x.tool);
  const found = rank(query);
  if (found.length || !query.trim()) return { tools: found, corrected: null };
  const raw = norm(query)
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean);
  const fixed = correctWords(raw, vocab ?? vocabulary(tools));
  if (fixed.every((w, i) => w === raw[i])) return { tools: [], corrected: null };
  const corrected = fixed.join(" ");
  const again = rank(corrected);
  return again.length ? { tools: again, corrected } : { tools: [], corrected: null };
}

/**
 * Herramientas que se parecen a una dirección que no existe (la página de «no encontrada»): las palabras de la ruta, sin
 * relleno («gratis», «online»), con las erratas corregidas contra el vocabulario del catálogo. Primero las que encajan con
 * todas las palabras; si ninguna, las que encajan con más.
 */
export function suggestFromPath<T extends Searchable>(path: string, tools: T[], limit = 6): T[] {
  let text = path.split("/").filter(Boolean).slice(1).join(" ");
  try {
    text = decodeURIComponent(text);
  } catch {
    // Una secuencia % rota se queda como está.
  }
  const raw = norm(text.replace(/\.[a-z]{2,4}$/i, ""))
    .split(/[^\p{L}\p{N}]+/u)
    .filter((w) => w && !STOP.has(w) && !FILLER.has(w));
  if (!raw.length) return [];
  // Solo cuentan las palabras del catálogo (después de corregir erratas) o con sinónimo. Una dirección no se escribe letra
  // a letra como el buscador: «/es/no-existe» proponía «Normalizar volumen» («no» como principio de palabra) y
  // «/en/does-not-exist», «Anotar PDF» («not» dentro de «annotate»).
  const vocab = vocabulary(tools.map((tool) => ({ ...tool, said: undefined })));
  // De las frases de la gente (D-446), solo las palabras con sustancia: «no se abre» no es de «/es/no-existe».
  for (const { said } of tools) for (const w of split(norm(said ?? ""))) if (w.length > 3) vocab.add(w);
  const fixed = correctWords(raw, vocab).filter((w) => vocab.has(w) || SYNONYMS[w]);
  if (!fixed.length) return [];
  const query = fixed.join(" ");
  // Solo las que se acercan a la mejor: «pdf a word» no trae todas las que nombran el PDF en la descripción.
  const top = (found: { tool: T; s: number }[]) => {
    const best = Math.max(0, ...found.map((x) => x.s));
    return found
      .filter((x) => x.s >= best * 0.65)
      .sort((a, b) => b.s - a.s)
      .slice(0, limit)
      .map((x) => x.tool);
  };
  const full = tools.map((tool) => ({ tool, s: matchScore(query, tool) })).filter((x) => x.s > 0);
  if (full.length) return top(full);
  if (fixed.length < 2) return [];
  // Ninguna tiene todas: las que tienen más palabras, y entre ellas la de más puntos.
  const partial = tools
    .map((tool) => {
      const scores = fixed.map((word) => matchScore(word, tool));
      return { tool, n: scores.filter((s) => s > 0).length, s: scores.reduce((a, b) => a + b, 0) };
    })
    .filter((x) => x.n > 0);
  const most = Math.max(0, ...partial.map((x) => x.n));
  return top(partial.filter((x) => x.n === most));
}
