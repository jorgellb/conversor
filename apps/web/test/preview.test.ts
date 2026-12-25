import { afterEach, describe, expect, it, vi } from "vitest";

import { copyKind, decodeText, fileType, previewKind, previewPlan } from "../src/lib/preview";

describe("qué se enseña de cada resultado (D-314)", () => {
  it("por la extensión, sin distinguir mayúsculas", () => {
    expect(previewKind("informe.PDF")).toBe("pdf");
    expect(previewKind("foto-sin-fondo.png")).toBe("image");
    expect(previewKind("cancion.mp3")).toBe("audio");
    expect(previewKind("clip.webm")).toBe("video");
    expect(previewKind("subtitulos.srt")).toBe("text");
    // Ni TIFF ni HEIC se pintan en un <img> de todos los navegadores; un ZIP no tiene nada que enseñar.
    expect(previewKind("escaneo.tiff")).toBeNull();
    expect(previewKind("foto.heic")).toBeNull();
    expect(previewKind("todo.zip")).toBeNull();
  });
});

describe("el recuadro se decide con lo que ya se sabe, a la vez que «Descargar»", () => {
  afterEach(() => vi.unstubAllGlobals());
  const file = (name: string, size = 100, local = false) => ({ name, size, local });
  const MB = 1024 * 1024;

  it("lo que pesa demasiado para enseñarlo, lo vacío y lo que no tiene vista previa, sin recuadro", () => {
    expect(previewPlan(file("informe.pdf", 20 * MB))).toBe("pdf");
    expect(previewPlan(file("informe.pdf", 20 * MB + 1))).toBeNull();
    expect(previewPlan(file("texto.txt", 50 * MB))).toBe("text");
    expect(previewPlan(file("texto.txt", 0))).toBeNull();
    expect(previewPlan(file("carta.docx"))).toBeNull();
  });

  it("un PDF que sale con contraseña lo dice sin probar a abrirlo", () => {
    expect(previewPlan(file("informe.pdf"), true)).toBe("locked");
    expect(previewPlan(file("foto.png"), true)).toBe("image");
  });

  it("con «ahorro de datos», nada del servidor salvo el reproductor", () => {
    vi.stubGlobal("navigator", { connection: { saveData: true } });
    vi.stubGlobal("document", { createElement: () => ({ canPlayType: () => "maybe" }) });
    expect(previewPlan(file("foto.png"))).toBeNull();
    expect(previewPlan(file("foto.png", 100, true))).toBe("image");
    expect(previewPlan(file("cancion.mp3"))).toBe("audio");
  });

  it("audio y vídeo, solo si el navegador los reproduce", () => {
    vi.stubGlobal("document", {
      createElement: (tag: string) => ({
        canPlayType: (type: string) => (tag === "video" && type === "video/mp4" ? "maybe" : ""),
      }),
    });
    expect(previewPlan(file("clip.mp4"))).toBe("video");
    expect(previewPlan(file("cancion.flac"))).toBeNull();
  });
});

describe("compartir y copiar el resultado (D-315)", () => {
  it("cada archivo se comparte con su tipo, no con el de descarga que pone el servidor", () => {
    expect(fileType("carta.pdf")).toBe("application/pdf");
    expect(fileType("foto.JPG")).toBe("image/jpeg");
    expect(fileType("hoja.xlsx")).toBe("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    expect(fileType("voz.opus")).toBe("audio/ogg");
    expect(fileType("clip.mov")).toBe("video/quicktime");
    expect(fileType("subtitulos.srt")).toBe("text/plain");
    expect(fileType("modelo.stl")).toBe("application/octet-stream");
  });

  it("se copia el texto entero hasta 1 MB y la imagen hasta 20 MB; ni PDF, ni SVG, ni GIF, ni ZIP", () => {
    expect(copyKind("texto.txt", 1024 * 1024)).toBe("text");
    expect(copyKind("texto.txt", 1024 * 1024 + 1)).toBeNull();
    expect(copyKind("datos.csv", 10)).toBe("text");
    expect(copyKind("foto.webp", 20 * 1024 * 1024)).toBe("image");
    expect(copyKind("foto.webp", 20 * 1024 * 1024 + 1)).toBeNull();
    expect(copyKind("logo.svg", 10)).toBeNull();
    expect(copyKind("animacion.gif", 10)).toBeNull();
    expect(copyKind("carta.pdf", 10)).toBeNull();
    expect(copyKind("todo.zip", 10)).toBeNull();
  });

  it("el texto se lee en UTF-8 o, con su marca, en UTF-16, y la marca no se copia", () => {
    expect(decodeText(new TextEncoder().encode("﻿Ñandú"))).toBe("Ñandú");
    const le = new Uint8Array([
      0xff,
      0xfe,
      ...[..."Ñu"].flatMap((c) => [c.charCodeAt(0) & 0xff, c.charCodeAt(0) >> 8]),
    ]);
    expect(decodeText(le)).toBe("Ñu");
    const be = new Uint8Array([
      0xfe,
      0xff,
      ...[..."Ñu"].flatMap((c) => [c.charCodeAt(0) >> 8, c.charCodeAt(0) & 0xff]),
    ]);
    expect(decodeText(be)).toBe("Ñu");
  });
});
