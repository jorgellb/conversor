// Cuándo el resultado dice «97 % menos» (D-473): si es lo mismo en menos sitio. Un GIF hecho con fotos, el texto de un PDF
// o un PDF unido también ocupan menos que lo que entró, pero eso no es un ahorro.
type Sized = { name: string; size: number };

const KINDS: [string, Set<string>][] = [
  ["image", new Set("jpg jpeg jfif png webp avif gif bmp tif tiff heic heif".split(" "))],
  ["audio", new Set("mp3 wav ogg oga opus m4a aac flac aif aiff weba wma amr".split(" "))],
  ["video", new Set("mp4 m4v webm ogv mov avi mkv wmv flv mpg mpeg 3gp".split(" "))],
];

/** Los formatos de foto, de sonido y de vídeo se comparan entre sí; los demás, solo con el mismo. */
function kindOf(name: string): string {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  return KINDS.find(([, exts]) => exts.has(ext))?.[0] ?? ext;
}

/** Porcentaje que se ahorra, o 0 si no hay o no viene a cuento. `outputs`, sin el ZIP que los junta. */
export function savingOf(slug: string, inputs: Sized[], outputs: Sized[]): number {
  const total = (list: Sized[]) => list.reduce((n, f) => n + f.size, 0);
  const [before, after] = [total(inputs), total(outputs)];
  if (!before || !after || after >= before) return 0;
  const kinds = (list: Sized[]) =>
    list
      .map((f) => kindOf(f.name))
      .toSorted()
      .join();
  if (!slug.startsWith("comprimir-") && kinds(inputs) !== kinds(outputs)) return 0;
  return Math.min(99, Math.round((1 - after / before) * 100)); // «100 % menos» no puede ser
}
