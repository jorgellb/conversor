// Avisos de resultado de las herramientas de navegador en el idioma de la página (D-42, D-86 y D-151).
// Las herramientas de 7.11 y 7.23 llevan sus textos en su propio módulo; aquí van los de las herramientas de PDF de F1 y F2.
/** Lo que se ha quitado de un documento de Office: la contraseña de apertura y cuántas protecciones de cada clase. */
export interface OfficeUnlock {
  opened: boolean;
  sheets: number;
  structure: number;
  editing: number;
  saving: number;
}

export type Locale = "es" | "en";

const oneDecimal = (n: number, locale: Locale) => n.toLocaleString(locale, { maximumFractionDigits: 1 });
const pages = (list: number[]) => list.map((p) => p + 1).join(", ");

export const NOTES = {
  es: {
    annotations: (n: number) => `${n} anotaciones estándar, editables en otros lectores.`,
    changes: (n: number) => `${n} cambios entre los dos documentos.`,
    nothingToCompare: (files: string[]) => `Sin texto que comparar (puede ser un escaneo): ${files.join(", ")}.`,
    printActualSize: "Al imprimir, elige «Tamaño real» en el diálogo.",
    printManualDuplex:
      "Imprime los anversos, da la vuelta al montón sin girarlo e imprime los reversos. Elige «Tamaño real».",
    officeShrunk: (file: string, n: number) =>
      n === 0
        ? `${file}: no llevaba imágenes que reducir; pesa menos por estar mejor comprimido.`
        : `${file}: ${n === 1 ? "1 imagen aligerada" : `${n} imágenes aligeradas`}; el texto y el diseño no han cambiado.`,
    officeUnlocked: (file: string, u: OfficeUnlock) => {
      const done = [
        u.opened && "se abre sin contraseña",
        u.sheets && (u.sheets === 1 ? "1 hoja desprotegida" : `${u.sheets} hojas desprotegidas`),
        u.structure && "ya se pueden añadir, mover y borrar hojas",
        u.editing && "se puede editar entero",
        u.saving && "se puede guardar sin contraseña de escritura",
      ].filter(Boolean);
      return done.length
        ? `${file}: ${done.join("; ")}.`
        : `${file}: no tenía contraseña ni protección que quitar, así que sale igual.`;
    },
    officeProtected:
      "Guarda bien la contraseña: sin ella no se puede abrir, y nadie puede recuperarla, tampoco nosotros.",
    officeFilm: (file: string, mb: number) =>
      `${file}: lleva ${oneDecimal(mb, "es")} MB de vídeo o sonido, que se quedan como estaban.`,
    posterSize: (width: number, height: number, cols: number, rows: number) =>
      `El póster mide ${oneDecimal(width, "es")} × ${oneDecimal(height, "es")} cm: ${cols} ${cols === 1 ? "hoja" : "hojas"} de ancho por ${rows} de alto.`,
    posterSheet: (row: number, col: number) => `Fila ${row}, hoja ${col}`,
    posterPage: (page: number) => `Página ${page}`,
    resizeLosesLinks: "Los enlaces y los campos de formulario no se conservan al cambiar el tamaño.",
    bookletPdf: "Imprime a doble cara volteando por el borde corto y dobla las hojas por la mitad.",
    bookletManual:
      "Imprime primero los anversos, da la vuelta al montón sin girarlo e imprime los reversos; después dobla las hojas por la mitad.",
    blankNotCropped: (page: number) => `Página ${page + 1}: en blanco, no se recorta.`,
    noAnnotations: (file: string) => `${file}: no tenía anotaciones que aplanar.`,
    noFields: (file: string) => `${file}: no tenía campos de formulario que aplanar.`,
    nothingToFlatten: (file: string) => `${file}: no tenía formulario ni anotaciones que aplanar.`,
    pageOverSize: "Alguna página supera por sí sola el tamaño máximo.",
    signatureLost: (files: string[]) =>
      files.length === 1
        ? `«${files[0]}» lleva una firma digital y, al cambiarlo, la firma deja de ser válida: guarda también el original firmado.`
        : `Estos archivos llevan una firma digital y, al cambiarlos, deja de ser válida: ${files.join(", ")}. Guarda también los originales firmados.`,
    watermarkNotFlattened: "No se ha podido aplanar en este navegador; la marca de agua se ha añadido sin aplanar.",
    xfaRemoved:
      "Se ha quitado la capa antigua de Adobe (XFA) del formulario: así tus datos se ven igual en todos los lectores.",
    xfaRemovedDesign: "El PDF tenía una capa XFA, que no es compatible: se ha quitado y los campos son AcroForm.",
    unknownFields: (names: string[]) => `Campos que no existen en el PDF: ${names.join(", ")}`,
    notFlattened: "Algunos campos no se han podido aplanar y siguen siendo editables.",
    imagesToPng: "Las imágenes WEBP, GIF y BMP se han convertido a PNG sin pérdida.",
    photosToJpg: "Las fotos WEBP se han guardado como JPG de alta calidad, para que el PDF no pese de más.",
    firstFrame: (f: string) => `${f}: era una animación; en el PDF está solo el primer fotograma.`,
    results: (n: number) => `${n} resultados.`,
    rasterized: (list: number[]) =>
      `Páginas convertidas en imagen: ${pages(list)}. Su texto ya no se puede seleccionar; puedes pasarlas por OCR.`,
    removedUnder: (list: number[]) =>
      `Se ha eliminado el contenido bajo las áreas en las páginas ${pages(list)}; el resto del texto sigue siendo seleccionable.`,
    objectsAsImage: (n: number) =>
      `${n} dibujo(s), imagen(es) o grupo(s) que tocaban un área se han convertido en imagen para borrar su parte tapada.`,
    annotationsRemoved: (n: number) => `Se han quitado ${n} anotación(es), enlace(s) o campo(s) que tocaban un área.`,
    metadataRemoved: "Se han quitado los metadatos del documento.",
    textAsImage: (list: number[]) =>
      `Páginas ${pages(list)}: el contenido bajo las áreas se ha eliminado, pero parte del texto de alrededor estaba en un mismo grupo con lo tapado y se ha convertido en imagen con él; ese texto ya no se puede seleccionar. Puedes pasar esas páginas por OCR.`,
    structureRemoved:
      "Se han quitado las etiquetas de accesibilidad y la capa XFA del documento, que podían repetir el texto tapado.",
    attachmentsNotCopied: (file: string, n: number) =>
      `«${file}» lleva ${n === 1 ? "un archivo adjunto, que no se copia" : `${n} archivos adjuntos, que no se copian`} al resultado.`,
    attachmentsRemoved: (n: number) =>
      `Se han quitado ${n} archivo(s) adjunto(s) del PDF, que podían repetir el texto tapado.`,
    scrubbed: (n: number) =>
      `El texto buscado se ha tapado también en ${n} sitio(s) del archivo que no se ven en la página (marcadores, comentarios, enlaces o campos).`,
  },
  en: {
    annotations: (n: number) => `${n} standard annotations, editable in other readers.`,
    changes: (n: number) => `${n} changes between the two documents.`,
    nothingToCompare: (files: string[]) => `No text to compare (it may be a scan): ${files.join(", ")}.`,
    printActualSize: "When printing, choose “Actual size” in the dialog.",
    printManualDuplex:
      "Print the fronts, turn the stack over without rotating it and print the backs. Choose “Actual size”.",
    officeShrunk: (file: string, n: number) =>
      n === 0
        ? `${file}: it had no pictures to reduce; it is smaller because it is better compressed.`
        : `${file}: ${n === 1 ? "1 picture made lighter" : `${n} pictures made lighter`}; the text and the design have not changed.`,
    officeUnlocked: (file: string, u: OfficeUnlock) => {
      const done = [
        u.opened && "it opens without a password",
        u.sheets && (u.sheets === 1 ? "1 sheet unprotected" : `${u.sheets} sheets unprotected`),
        u.structure && "sheets can be added, moved and deleted again",
        u.editing && "all of it can be edited",
        u.saving && "it can be saved without a write password",
      ].filter(Boolean);
      return done.length
        ? `${file}: ${done.join("; ")}.`
        : `${file}: it had no password or protection to remove, so it comes out the same.`;
    },
    officeProtected:
      "Keep the password safe: without it the file cannot be opened, and nobody can recover it, not even us.",
    officeFilm: (file: string, mb: number) =>
      `${file}: it has ${oneDecimal(mb, "en")} MB of video or sound, which are left as they were.`,
    posterSize: (width: number, height: number, cols: number, rows: number) =>
      `The poster measures ${oneDecimal(width, "en")} × ${oneDecimal(height, "en")} cm: ${cols} ${cols === 1 ? "sheet" : "sheets"} wide by ${rows} high.`,
    posterSheet: (row: number, col: number) => `Row ${row}, sheet ${col}`,
    posterPage: (page: number) => `Page ${page}`,
    resizeLosesLinks: "Links and form fields are not kept when the size changes.",
    bookletPdf: "Print double-sided flipping on the short edge and fold the sheets in half.",
    bookletManual:
      "Print the fronts first, turn the stack over without rotating it and print the backs; then fold the sheets in half.",
    blankNotCropped: (page: number) => `Page ${page + 1}: blank, not cropped.`,
    noAnnotations: (file: string) => `${file}: it had no annotations to flatten.`,
    noFields: (file: string) => `${file}: it had no form fields to flatten.`,
    nothingToFlatten: (file: string) => `${file}: it had no form or annotations to flatten.`,
    pageOverSize: "Some page is larger than the maximum size on its own.",
    signatureLost: (files: string[]) =>
      files.length === 1
        ? `“${files[0]}” carries a digital signature, and changing it makes that signature invalid: keep the signed original too.`
        : `These files carry a digital signature, and changing them makes it invalid: ${files.join(", ")}. Keep the signed originals too.`,
    watermarkNotFlattened: "This browser could not flatten the file; the watermark was added without flattening.",
    xfaRemoved: "The old Adobe layer (XFA) was removed from the form, so your data looks the same in every reader.",
    xfaRemovedDesign: "The PDF had an XFA layer, which is not supported: it was removed and the fields are AcroForm.",
    unknownFields: (names: string[]) => `Fields that do not exist in the PDF: ${names.join(", ")}`,
    notFlattened: "Some fields could not be flattened and are still editable.",
    imagesToPng: "WEBP, GIF and BMP images were converted to lossless PNG.",
    photosToJpg: "WEBP photos were saved as high-quality JPG, so the PDF is not heavier than it needs to be.",
    firstFrame: (f: string) => `${f}: it was an animation; the PDF only has the first frame.`,
    results: (n: number) => `${n} results.`,
    rasterized: (list: number[]) =>
      `Pages turned into images: ${pages(list)}. Their text can no longer be selected; you can run them through OCR.`,
    removedUnder: (list: number[]) =>
      `The content under the areas was removed on pages ${pages(list)}; the rest of the text can still be selected.`,
    objectsAsImage: (n: number) =>
      `${n} drawing(s), image(s) or group(s) touching an area were turned into an image to erase their covered part.`,
    annotationsRemoved: (n: number) => `${n} annotation(s), link(s) or field(s) touching an area were removed.`,
    metadataRemoved: "The document metadata was removed.",
    textAsImage: (list: number[]) =>
      `Pages ${pages(list)}: the content under the areas was removed, but part of the text around it was in the same group as the covered content and was turned into an image with it; that text can no longer be selected. You can run those pages through OCR.`,
    structureRemoved:
      "The document's accessibility tags and XFA layer were removed, as they could repeat the covered text.",
    attachmentsNotCopied: (file: string, n: number) =>
      `“${file}” has ${n === 1 ? "an attached file, which is not copied" : `${n} attached files, which are not copied`} to the result.`,
    attachmentsRemoved: (n: number) =>
      `${n} file attachment(s) were removed from the PDF, as they could repeat the covered text.`,
    scrubbed: (n: number) =>
      `The redacted text was covered in ${n} piece(s) of text in the file that are not shown on the page (bookmarks, comments, links or fields).`,
  },
} satisfies Record<Locale, Record<string, unknown>>;

/** Textos de aviso del idioma pedido (español si no llega o no se conoce). */
export function notesFor(locale?: string): (typeof NOTES)["es"] {
  return NOTES[locale === "en" ? "en" : "es"];
}
