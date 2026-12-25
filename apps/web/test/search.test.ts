import { describe, expect, it } from "vitest";

import { TOOLS } from "../src/lib/registry";
import { findTools, matchScore, suggestFromPath, vocabulary } from "../src/lib/search";
import { searchIndex } from "../src/lib/search-index";
import { SAID_SLUGS, saidOf } from "../src/lib/search-words";

const best = (query: string, locale: "es" | "en" = "es") =>
  TOOLS.map((t) => ({
    slug: t.slug_es,
    s: matchScore(query, {
      name: locale === "es" ? t.name_es : t.name_en,
      slug: locale === "es" ? t.slug_es : t.slug_en,
      summary: "",
    }),
  }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s)
    .map((x) => x.slug);

describe("buscador de herramientas (D-277)", () => {
  it.each([
    ["pasar pdf a word", "pdf-a-word"],
    ["juntar pdf", "unir-pdf"],
    ["PDF a Word", "pdf-a-word"],
    ["reducir pdf", "comprimir-pdf"],
    ["dividir pdf", "dividir-pdf"],
  ])("«%s» encuentra %s", (query, slug) => expect(best(query)[0]).toBe(slug));
  it("«convertir heic» encuentra herramientas de HEIC", () =>
    expect(best("convertir heic").some((s) => s.includes("heic"))).toBe(true));
  it("en inglés", () => expect(best("merge pdf", "en")).toContain("unir-pdf"));
  it("lo que no existe no encaja", () => expect(best("zapatos rojos")).toEqual([]));
});

describe("propuestas de la página de «no encontrada» (D-301)", () => {
  const catalog = (locale: "es" | "en") =>
    TOOLS.filter((t) => !t.canonical_of).map((t) => ({
      slug: locale === "es" ? t.slug_es : t.slug_en,
      name: locale === "es" ? t.name_es : t.name_en,
      summary: locale === "es" ? t.summary_es : t.summary_en,
      extra: locale === "es" ? `${t.name_en} ${t.slug_en}` : `${t.name_es} ${t.slug_es}`,
      said: saidOf(t.slug_es, locale),
    }));
  const suggest = (path: string, locale: "es" | "en" = "es") =>
    suggestFromPath(path, catalog(locale)).map((t) => t.slug);
  it.each([
    ["/es/convertir-pdf-a-word-gratis", "pdf-a-word"],
    ["/es/comprmir-pdf", "comprimir-pdf"],
    ["/es/unir-pdf-online", "unir-pdf"],
    ["/es/compress-pdf-online", "comprimir-pdf"],
    ["/es/pdf/a/excel", "pdf-a-excel"],
    ["/es/jpg-a-png-gratis", "jpg-a-png"],
    // Con las palabras de la gente (D-446).
    ["/es/poner-contrasena-a-pdf", "proteger-pdf"],
    ["/es/quitar-clave-pdf-online", "desbloquear-pdf"],
    ["/es/sacar-paginas-pdf", "extraer-paginas-pdf"],
  ])("«%s» propone primero %s", (path, slug) => expect(suggest(path)[0]).toBe(slug));
  it("en inglés, con errata y plural", () => {
    expect(suggest("/en/compres-pdf", "en")[0]).toBe("compress-pdf");
    expect(suggest("/en/merge-pdfs", "en")[0]).toBe("merge-pdf");
  });
  it("solo las cercanas a la mejor", () =>
    expect(suggest("/es/convertir-pdf-a-word-gratis")).toEqual(["pdf-a-word", "word-a-pdf", "word-a-pdf-accesible"]));
  it("nada que proponer", () => {
    expect(suggest("/es/zapatos")).toEqual([]);
    expect(suggest("/es")).toEqual([]);
    expect(suggest("/es/%E0%A4")).toEqual([]);
  });
  it("las palabras que no son del catálogo no cuentan, ni como principio ni dentro de otra", () => {
    // Antes: «no» → «Normalizar volumen»; «not» → «Anotar PDF» y «Keynote a PDF».
    expect(suggest("/es/no-existe")).toEqual([]);
    expect(suggest("/en/does-not-exist", "en")).toEqual([]);
    expect(suggest("/es/no-existe-unir-pdf")[0]).toBe("unir-pdf");
  });
});

describe("buscador de la cabecera (D-312)", () => {
  const es = searchIndex("es");
  const en = searchIndex("en");
  const find = (query: string, index = es) => findTools(query, index.tools, 8);
  it.each([
    ["comprmir pdf", "comprimir-pdf", "comprimir pdf"],
    ["pdf a wrod", "pdf-a-word", "pdf a word"],
    ["unri pdf", "unir-pdf", "unir pdf"],
  ])("«%s» corrige la errata y encuentra %s", (query, id, corrected) => {
    const found = find(query);
    expect(found.tools[0]?.id).toBe(id);
    expect(found.corrected).toBe(corrected);
  });
  it("sin errata no dice que corrige, y lo que no existe no encuentra nada", () => {
    expect(find("unir pdf")).toMatchObject({ corrected: null });
    expect(find("unir pdf").tools[0].id).toBe("unir-pdf");
    expect(find("zapatos rojos")).toEqual({ tools: [], corrected: null });
  });
  it("en inglés, con la dirección y el nombre en inglés", () => {
    const found = find("compres pdf", en);
    expect(found.tools[0]).toMatchObject({ id: "comprimir-pdf", href: "/en/compress-pdf", name: "Compress PDF" });
  });
  it("busca también por los formatos y por el nombre de los alias", () => {
    expect(find("pub").tools.map((t) => t.id)).toContain("publisher-a-pdf");
    expect(es.tools.some((t) => t.id === "pub-a-pdf")).toBe(false);
    expect(find("docx").tools.length).toBeGreaterThan(0);
  });
  it.each([
    "redactar",
    "tachar",
    "ocultar datos",
    "anonimizar",
    "redact",
    "censurar",
    "tapar datos",
    "redac",
    "redctar pdf",
  ])("«%s» encuentra «Censurar PDF», que se llamaba «Redactar PDF»", (query) =>
    expect(find(query).tools.find((t) => t.id === "redactar-pdf")).toMatchObject({
      name: "Censurar PDF",
      href: "/es/censurar-pdf",
    }),
  );
  it("«redactar» también es escribir", () =>
    expect(find("redactar").tools.map((t) => t.id)).toEqual(["escribir-pdf", "redactar-pdf", "censurar-imagen"]));
  // D-446: como lo escribe la gente, que casi nunca usa las palabras del nombre. Antes, ninguna de estas daba nada.
  it.each([
    ["bajar peso pdf", "comprimir-pdf"],
    ["difuminar cara", "censurar-imagen"],
    ["pixelar una foto", "censurar-imagen"],
    ["ocultar matricula", "censurar-imagen"],
    ["tapar dni", "censurar-imagen"],
    ["girar foto", "girar-imagen"],
    ["espejo foto", "girar-imagen"],
    ["marca de agua en foto", "marca-de-agua-imagen"],
    ["poner logo a una foto", "marca-de-agua-imagen"],
    ["marca de agua", "marca-de-agua-pdf"],
    ["foto en blanco y negro", "ajustar-imagen"],
    ["pdf en blanco y negro", "pdf-escala-de-grises"],
    ["aclarar foto", "ajustar-imagen"],
    ["enderezar foto", "escaner-pdf"],
    ["gif a video", "gif-a-mp4"],
    ["video a gif", "video-a-gif"],
    ["mp3 a texto", "transcribir-audio"],
    ["imagen a iconos", "crear-favicon"],
    ["hacer pdf mas pequeño", "comprimir-pdf"],
    ["sacar paginas de un pdf", "extraer-paginas-pdf"],
    ["quitar hojas pdf", "eliminar-paginas-pdf"],
    ["poner contraseña pdf", "proteger-pdf"],
    ["quitar clave pdf", "desbloquear-pdf"],
    ["pdf escaneado a word", "pdf-a-word"],
    ["sacar audio de video", "mp4-a-mp3"],
    ["juntar canciones", "unir-audios"],
    ["subir volumen", "normalizar-volumen"],
    ["leer texto de una foto", "imagen-a-texto"],
    ["ver archivo p7m", "p7m-a-pdf"],
    ["abrir archivo pub", "publisher-a-pdf"],
    ["comparar documentos", "comparar-pdf"],
    ["captura de pantalla", "captura-web"],
    ["cambiar texto de un pdf", "pdf-a-word"],
    ["curriculum", "solicitud-de-empleo-pdf"],
    ["hacer gif", "crear-gif"],
    ["juntar pdfs", "unir-pdf"],
    ["imprimir poster en varias hojas", "poster-en-varias-hojas"],
    ["dividir imagen en varias hojas", "poster-en-varias-hojas"],
    ["cartel grande", "poster-en-varias-hojas"],
    ["dividir imagen", "dividir-imagen"],
    ["comprimir word", "comprimir-office"],
    ["comprimir powerpoint", "comprimir-office"],
    ["reducir tamaño pptx", "comprimir-office"],
    ["comprimir excel", "comprimir-office"],
    ["quitar contraseña excel", "desbloquear-office"],
    ["quitar contraseña word", "desbloquear-office"],
    ["desproteger hoja de excel", "desbloquear-office"],
    ["poner contraseña a un word", "proteger-office"],
    ["proteger excel", "proteger-office"],
    ["quitar contraseña pdf", "desbloquear-pdf"],
    ["crear gif", "crear-gif"],
    ["unir word", "unir-word"],
    ["juntar documentos word", "unir-word"],
    ["unir docx", "unir-word"],
    ["varios word en uno", "unir-word"],
    ["unir documentos", "unir-word"],
    ["unir powerpoint", "unir-powerpoint"],
    ["juntar presentaciones", "unir-powerpoint"],
    ["unir diapositivas de varios ppt", "unir-powerpoint"],
    ["dividir excel", "dividir-excel"],
    ["separar hojas de excel", "dividir-excel"],
    ["guardar cada hoja en un archivo", "dividir-excel"],
    ["dividir powerpoint", "dividir-powerpoint"],
    ["separar diapositivas", "dividir-powerpoint"],
    ["extraer diapositivas de un pptx", "dividir-powerpoint"],
    ["dividir word", "dividir-word"],
    ["separar páginas de word", "dividir-word"],
    ["separar capítulos de un docx", "dividir-word"],
    ["dividir csv", "dividir-csv"],
    ["partir un csv muy grande", "dividir-csv"],
    ["unir excel", "unir-excel"],
    ["juntar varios excel en uno", "unir-excel"],
    ["combinar hojas de excel", "unir-excel"],
    ["consolidar excel", "unir-excel"],
    ["unir csv", "unir-csv"],
    ["quitar filas repetidas", "unir-csv"],
    ["unir pdf", "unir-pdf"],
    ["doc a docx", "doc-a-docx"],
    ["rtf a word", "doc-a-docx"],
    ["word antiguo", "doc-a-docx"],
    ["xls a xlsx", "xls-a-xlsx"],
    ["excel 2003", "xls-a-xlsx"],
    ["ppt a pptx", "ppt-a-pptx"],
    ["editar pps", "ppt-a-pptx"],
    ["jpg a gif", "crear-gif"],
    ["gif con fotos", "crear-gif"],
    ["mp4 a gif", "video-a-gif"],
    ["crear zip", "crear-zip"],
    ["comprimir archivos", "crear-zip"],
    ["comprimir carpeta", "crear-zip"],
    ["zip con contraseña", "crear-zip"],
    ["descomprimir zip", "extraer-archivo-online"],
    ["comprimir audio", "comprimir-audio"],
    ["convertir audio", "convertir-audio"],
    ["wav a flac", "convertir-audio"],
    ["mp3 a m4a", "convertir-audio"],
    ["mp4 a wav", "convertir-audio"],
    ["mp3 a wav", "mp3-a-wav"],
    ["flac a mp3", "flac-a-mp3"],
    ["comprimir mp3", "comprimir-audio"],
    ["reducir tamaño de un audio", "comprimir-audio"],
    ["dividir imagen en partes", "dividir-imagen"],
    ["cortar foto en trozos", "dividir-imagen"],
    ["cuadrícula instagram", "dividir-imagen"],
    ["patrón de costura", "poster-en-varias-hojas"],
  ])("«%s» encuentra primero %s", (query, id) =>
    expect(find(query)).toMatchObject({ corrected: null, tools: [{ id }, ...find(query).tools.slice(1)] }),
  );
  it.each([
    ["e sign", "firmar-pdf"],
    ["ebook to pdf", "epub-a-pdf"],
    ["unzip", "extraer-archivo-online"],
    ["website to pdf", "web-a-pdf"],
    ["text to speech", "pdf-a-audio"],
    ["make pdf smaller", "comprimir-pdf"],
    ["flip image", "girar-imagen"],
    ["watermark photo", "marca-de-agua-imagen"],
    ["brighten photo", "ajustar-imagen"],
    ["gif to video", "gif-a-mp4"],
    ["large print poster", "poster-en-varias-hojas"],
    ["split image into pieces", "dividir-imagen"],
    ["instagram grid", "dividir-imagen"],
    ["split powerpoint", "dividir-powerpoint"],
    ["split word document", "dividir-word"],
    ["extract pages from word", "dividir-word"],
    ["compress powerpoint", "comprimir-office"],
    ["reduce word file size", "comprimir-office"],
    ["remove excel password", "desbloquear-office"],
    ["unprotect excel sheet", "desbloquear-office"],
    ["password protect excel", "proteger-office"],
    ["gif maker", "crear-gif"],
    ["zip files", "crear-zip"],
    ["compress folder", "crear-zip"],
    ["compress mp3", "comprimir-audio"],
    ["wav to flac", "convertir-audio"],
    ["convert audio", "convertir-audio"],
    ["reduce audio size", "comprimir-audio"],
  ])("en inglés, «%s» encuentra primero %s", (query, id) => expect(find(query, en).tools[0]?.id).toBe(id));
  it("«hacer gif» vale para fotos y para un vídeo: salen las dos, una detrás de otra", () =>
    expect(
      find("hacer gif")
        .tools.slice(0, 2)
        .map((t) => t.id),
    ).toEqual(["crear-gif", "video-a-gif"]));
  it("no promete lo que no hay, y el nombre sigue mandando", () => {
    for (const query of ["grabar pantalla", "mapa mental", "tarjeta de visita"]) expect(find(query).tools).toEqual([]);
    expect(find("pdf a word").tools[0].id).toBe("pdf-a-word");
    expect(find("word a pdf").tools[0].id).toBe("word-a-pdf");
  });
  it("todas las frases son de herramientas que existen", () => {
    const slugs = new Set(TOOLS.filter((t) => !t.canonical_of).map((t) => t.slug_es));
    expect(SAID_SLUGS.filter((slug) => !slugs.has(slug))).toEqual([]);
  });
  it("sin las apagadas, y las más usadas existen", () => {
    expect(es.tools.some((t) => t.id === "heic-a-pdf")).toBe(false);
    expect(es.popular).toEqual([
      "comprimir-pdf",
      "unir-pdf",
      "word-a-pdf",
      "pdf-a-word",
      "jpg-a-pdf",
      "pdf-a-jpg",
      "ocr-pdf",
      "dividir-pdf",
    ]);
    expect(vocabulary(es.tools).has("comprimir")).toBe(true);
  });
});
