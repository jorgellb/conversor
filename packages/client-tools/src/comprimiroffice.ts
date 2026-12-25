// comprimir-office (D-464): Word, PowerPoint, Excel y LibreOffice con menos peso. Lo que pesa son las fotos: cada una se deja
// con los píxeles que se ven en su sitio y se vuelve a comprimir. El texto, el diseño y lo demás no se tocan.
import { derivedName, extOf, withBatchZip, type InFile, type OutFile, type Progress, type ToolResult } from "./common";
import { exifOrientation, extractExif, insertExif } from "./exif";
import type { ImageCodec } from "./imagetools";
import { DECODE_MAX_PIXELS } from "./inputs";
import { jpegLayout, orientationOnlyExif, removeMetadata } from "./metadata";
import { notesFor, type Locale } from "./notes";
import { attribute, drawingUses, eachTag, neededScale, odfUses, pageInches, type Uses } from "./officeimages";
import { encryptOffice } from "./officecrypto";
import { OFFICE_MIME, openPackage, pack, unlockOffice, type Package } from "./officepackage";
import { hasAlpha } from "./rasters";
import type { PdfRenderer } from "./render";
import { imageSize, isAnimated, sniffImage } from "./sniff";
import { tiffPage, tiffPages } from "./tiff";

export interface ComprimirOfficeOptions {
  nivel: "impresion" | "pantalla" | "correo";
  /** Un PNG que es una foto pasa a JPG, que pesa mucho menos. */
  fotos_png: boolean;
}

/** Los mismos puntos por pulgada que «Comprimir imágenes» de Office. */
const LEVELS: Record<ComprimirOfficeOptions["nivel"], { dpi: number; quality: number }> = {
  impresion: { dpi: 220, quality: 0.85 },
  pantalla: { dpi: 150, quality: 0.8 },
  correo: { dpi: 96, quality: 0.7 },
};

/** Por debajo no compensa: iconos y viñetas. */
const LEAST_BYTES = 8 * 1024;
const FILM = /\.(mp4|m4[av]|mov|wmv|avi|mpe?g|mp3|wma|wav|aiff?)$/i;

const decoder = new TextDecoder();
const encoder = new TextEncoder();

interface Relation {
  id: string;
  path: string;
}

const RELS = /^(.*?)_rels\/([^/]+)\.rels$/;

/** «../media/image1.png» visto desde «ppt/slides/» → «ppt/media/image1.png». */
function partOf(names: Map<string, string>, base: string, target: string): string {
  const path = target.startsWith("/") ? target : `/${base}${target}`;
  const out: string[] = [];
  for (const step of path.split("/"))
    if (step === "..") out.pop();
    else if (step && step !== ".") out.push(step);
  const joined = out.join("/");
  let plain = joined;
  try {
    plain = decodeURIComponent(joined);
  } catch {
    // Un «%» suelto en el nombre: se toma como está.
  }
  return names.get(plain.toLowerCase()) ?? names.get(joined.toLowerCase()) ?? plain;
}

function relations({ names }: Package, xml: string, base: string): Relation[] {
  const list: Relation[] = [];
  eachTag(xml, (name, attrs) => {
    const target = attribute(attrs, "Target");
    if (name === "Relationship" && target && attribute(attrs, "TargetMode") !== "External")
      list.push({ id: attribute(attrs, "Id") ?? "", path: partOf(names, base, target) });
  });
  return list;
}

/** Cada imagen del documento con las veces que se usa. */
function imageUses(doc: Package): { uses: Uses; page: { width: number; height: number } } {
  const { files, odf } = doc;
  const text = (path: string) => (files[path] ? decoder.decode(files[path]) : "");
  if (odf) {
    const [content, styles] = [text("content.xml"), text("styles.xml")];
    const uses = odfUses(content);
    for (const [path, list] of odfUses(styles)) uses.set(path, [...(uses.get(path) ?? []), ...list]);
    return { uses, page: pageInches(styles + content) };
  }
  const uses: Uses = new Map();
  for (const path of Object.keys(files)) {
    const m = RELS.exec(path);
    if (!m) continue;
    const images = relations(doc, text(path), m[1]).filter((r) => /\/media\//.test(r.path) && files[r.path]);
    if (!images.length) continue;
    const drawn = drawingUses(text(m[1] + m[2]));
    for (const { id, path: image } of images)
      uses.set(image, [...(uses.get(image) ?? []), ...(drawn.get(id) ?? ["page" as const])]);
  }
  return { uses, page: pageInches(text("ppt/presentation.xml") || text("word/document.xml")) };
}

/** CMYK: cada programa lo pasa a pantalla a su manera, así que no se toca. */
function isCmyk(bytes: Uint8Array): boolean {
  const frame = jpegLayout(bytes).segments.find(
    ({ marker: m }) => m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc,
  );
  return !frame || bytes[frame.start + 9] > 3;
}

interface Lighter {
  bytes: Uint8Array;
  ext: "jpg" | "png";
}

async function lighten(
  bytes: Uint8Array,
  scaleFor: (size: { width: number; height: number }) => number,
  o: ComprimirOfficeOptions,
  codec: ImageCodec,
  renderer?: PdfRenderer,
): Promise<Lighter | null> {
  const kind = sniffImage(bytes);
  if (kind !== "jpg" && kind !== "png" && kind !== "bmp" && kind !== "tiff") return null;
  if (isAnimated(bytes, kind) || !codec.rgba || !codec.fromRgba) return null;
  const declared = imageSize(bytes);
  if (declared && declared.width * declared.height > DECODE_MAX_PIXELS) return null;
  const { quality } = LEVELS[o.nivel];
  let img;
  let turn = 1;
  if (kind === "jpg") {
    if (isCmyk(bytes)) return null;
    // Sin su giro al abrirla: los píxeles se quedan como estaban y el giro se vuelve a apuntar igual.
    turn = exifOrientation(extractExif(bytes));
    img = await codec.decode({ name: "imagen.jpg", bytes: removeMetadata(bytes, "jpg", "todo", false).bytes });
  } else if (kind === "tiff") {
    const { buffer, pages } = tiffPages(bytes);
    img = await codec.fromRgba(await tiffPage(buffer, pages[0], renderer));
  } else img = await codec.decode({ name: `imagen.${kind}`, bytes });
  try {
    const scale = scaleFor(img);
    const size = {
      width: Math.max(1, Math.round(img.width * scale)),
      height: Math.max(1, Math.round(img.height * scale)),
    };
    if (kind === "jpg") {
      const jpg = await codec.encode(img, { ...size, format: "jpg", quality });
      return { bytes: turn === 1 ? jpg : insertExif(jpg, orientationOnlyExif(turn)), ext: "jpg" };
    }
    const photo = o.fotos_png && !hasAlpha(await codec.rgba(img, size));
    const jpg = photo ? await codec.encode(img, { ...size, format: "jpg", quality }) : null;
    const png = await codec.encode(img, { ...size, format: "png", quality: 1 });
    // Una captura o un gráfico siguen en PNG: ahí el JPG apenas ahorra y ensucia las letras.
    return jpg && jpg.length * 2 < png.length ? { bytes: jpg, ext: "jpg" } : { bytes: png, ext: "png" };
  } finally {
    codec.close?.(img);
  }
}

const EXTENSIONS: Record<string, RegExp> = { jpg: /\.jpe?g$/i, png: /\.png$/i };

/** Cambia la ruta de las imágenes que han pasado a otro formato en todo lo que las nombra. */
function rename(doc: Package, renamed: Map<string, string>): void {
  const { files, odf } = doc;
  const edit = (path: string, change: (xml: string) => string) => {
    if (files[path]) files[path] = encoder.encode(change(decoder.decode(files[path])));
  };
  const swap = (tag: string, name: string, to: string) =>
    tag.replace(
      new RegExp(`((?:^|\\s)(?:[\\w.-]+:)?${name}\\s*=\\s*)(?:"[^"]*"|'[^']*')`),
      (_m, before) => `${before}"${to}"`,
    );
  const mimeOf = (path: string) => (EXTENSIONS.jpg.test(path) ? "image/jpeg" : "image/png");
  const TAGS = /<[^\s<>/!?]+(?:[^<>"']|"[^"]*"|'[^']*')*>/g;
  if (odf) {
    for (const path of ["content.xml", "styles.xml", "META-INF/manifest.xml"])
      edit(path, (xml) =>
        xml.replace(TAGS, (tag) => {
          const name = path.startsWith("META") ? "full-path" : "href";
          if (!tag.includes(name)) return tag;
          const to = renamed.get(attribute(tag, name)?.replace(/^\.\//, "") ?? "");
          if (!to) return tag;
          return swap(swap(swap(tag, name, to), "media-type", mimeOf(to)), "mime-type", mimeOf(to));
        }),
      );
    return;
  }
  for (const path of Object.keys(files)) {
    const m = RELS.exec(path);
    if (!m) continue;
    const xml = decoder.decode(files[path]);
    if (!relations(doc, xml, m[1]).some((r) => renamed.has(r.path))) continue;
    edit(path, () =>
      xml.replace(TAGS, (tag) => {
        const target = attribute(tag, "Target");
        const to =
          target && attribute(tag, "TargetMode") !== "External" && renamed.get(partOf(doc.names, m[1], target));
        // Solo cambia el nombre: la carpeta, relativa o no, se deja como estaba escrita.
        return to ? swap(tag, "Target", target.replace(/[^/]*$/, to.split("/").at(-1)!)) : tag;
      }),
    );
  }
  edit("[Content_Types].xml", (xml) => {
    const known = new Set<string>();
    const fixed = xml.replace(TAGS, (tag) => {
      const ext = attribute(tag, "Extension");
      if (ext) known.add(ext.toLowerCase());
      const part = attribute(tag, "PartName");
      const to = part && renamed.get(partOf(doc.names, "", part));
      return to ? swap(swap(tag, "PartName", `/${to}`), "ContentType", mimeOf(to)) : tag;
    });
    const missing = [...new Set([...renamed.values()].map(extOf))].filter((ext) => !known.has(ext));
    const extra = missing.map((ext) => `<Default Extension="${ext}" ContentType="${mimeOf(`.${ext}`)}"/>`).join("");
    return fixed.replace(/(<(?:[\w.-]+:)?Types(?:[^<>"']|"[^"]*"|'[^']*')*>)/, (open) => open + extra);
  });
}

export async function comprimirOffice(
  files: InFile[],
  o: ComprimirOfficeOptions,
  codec: ImageCodec,
  renderer?: PdfRenderer,
  progress?: Progress,
  locale: Locale = "es",
  passwords?: Record<string, string>,
): Promise<ToolResult> {
  const t = notesFor(locale);
  const outputs: OutFile[] = [];
  const notes: string[] = [];
  const signed: string[] = [];
  for (const [i, file] of files.entries()) {
    // Con contraseña, se abre con ella y el resultado la conserva.
    const { open, password } = unlockOffice(file, passwords);
    const doc = openPackage(open);
    const names = Object.keys(doc.files);
    const { uses, page } = imageUses(doc);
    const images = [...uses].filter(([path]) => (doc.files[path]?.length ?? 0) >= LEAST_BYTES);
    const renamed = new Map<string, string>();
    let count = 0;
    for (const [n, [path, list]] of images.entries()) {
      let light: Lighter | null = null;
      try {
        light = await lighten(
          doc.files[path],
          (size) => neededScale(size, list, page, LEVELS[o.nivel].dpi),
          o,
          codec,
          renderer,
        );
      } catch {
        // Una imagen que no se puede leer se queda como estaba: el resto del documento sí se aligera.
      }
      // Si apenas ahorra, no merece otra pasada de compresión.
      if (light && light.bytes.length < (doc.packed.get(path) ?? doc.files[path].length) * 0.9) {
        count += 1;
        if (EXTENSIONS[light.ext].test(path)) doc.files[path] = light.bytes;
        else {
          const base = path.replace(/\.[^./]*$/, "");
          let to = `${base}.${light.ext}`;
          for (let k = 2; doc.names.has(to.toLowerCase()); k += 1) to = `${base}-${k}.${light.ext}`;
          doc.names.set(to.toLowerCase(), to);
          delete doc.files[path];
          doc.files[to] = light.bytes;
          renamed.set(path, to);
        }
      }
      progress?.((i + (n + 1) / images.length) / files.length);
    }
    if (renamed.size) rename(doc, renamed);
    const bytes = pack(doc);
    const ext = OFFICE_MIME[extOf(file.name)] ? extOf(file.name) : "docx";
    const base = { name: derivedName(file.name, "-comprimido", ext), mime: OFFICE_MIME[ext] };
    if (bytes.length < file.bytes.length * 0.98) {
      outputs.push({ ...base, bytes: password === undefined ? bytes : encryptOffice(bytes, password) });
      notes.push(t.officeShrunk(file.name, count));
      if (names.some((name) => /^_xmlsignatures\/.*\.xml$|^META-INF\/documentsignatures\.xml$/i.test(name)))
        signed.push(file.name);
    } else {
      outputs.push({ ...base, bytes: file.bytes, note: "NOT_SMALLER" });
    }
    const film = names.filter((name) => FILM.test(name)).reduce((sum, name) => sum + (doc.packed.get(name) ?? 0), 0);
    if (film > 1024 * 1024) notes.push(t.officeFilm(file.name, film / 1024 / 1024));
    progress?.((i + 1) / files.length);
  }
  if (signed.length) notes.push(t.signatureLost(signed));
  return { outputs: withBatchZip(outputs, "documentos-comprimidos.zip"), notes };
}
