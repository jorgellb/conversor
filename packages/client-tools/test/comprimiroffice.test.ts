// comprimir-office (D-464): cada imagen, con los píxeles que se ven en su sitio; lo demás, byte a byte como estaba.
import { strFromU8, strToU8, unzipSync, zipSync, type Zippable } from "fflate";
import { describe, expect, it } from "vitest";

import type { ComprimirOfficeOptions } from "../src/comprimiroffice";
import { exifOrientation, extractExif, insertExif } from "../src/exif";
import { runClientTool } from "../src/index";
import { orientationOnlyExif } from "../src/metadata";
import { drawingUses, neededScale, odfUses, pageInches } from "../src/officeimages";
import { rgba, type Rgba } from "../src/rasters";
import { imageSize } from "../src/sniff";
import { nodeCodec } from "./image-node";

const EMU = 914_400;
const OPTIONS: ComprimirOfficeOptions = { nivel: "pantalla", fotos_png: true };
const run = (files: { name: string; bytes: Uint8Array }[], options: Partial<ComprimirOfficeOptions> = {}) =>
  runClientTool("comprimir-office", files, { ...OPTIONS, ...options }, { codec: nodeCodec() });

/** Una foto (ruido suave, que en PNG pesa mucho) o un gráfico de dos colores. */
function picture(width: number, height: number, kind: "foto" | "grafico" | "transparente"): Rgba {
  const px = rgba(width, height);
  let seed = 7;
  for (let i = 0; i < px.data.length; i += 4) {
    const [x, y] = [(i / 4) % width, Math.floor(i / 4 / width)];
    seed = (seed * 1103515245 + 12345) % 2147483648;
    const noise = (seed >> 16) % 24;
    if (kind === "grafico") px.data.set((x >> 5) % 2 ? [255, 255, 255, 255] : [20, 60, 160, 255], i);
    else
      px.data.set(
        [(x * 200) / width + noise, (y * 200) / height + noise, 90 + noise, kind === "foto" ? 255 : (x * 255) / width],
        i,
      );
  }
  return px;
}
async function encoded(width: number, height: number, kind: Parameters<typeof picture>[2], format: "jpg" | "png") {
  const codec = nodeCodec();
  const img = await codec.fromRgba!(picture(width, height, kind));
  return codec.encode(img, { width, height, format, quality: 0.95 });
}

const REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const rels = (list: [id: string, target: string, extra?: string][]) =>
  `<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">${list
    .map(([id, target, extra = ""]) => `<Relationship Id="${id}" Type="${REL}/image" Target="${target}"${extra}/>`)
    .join("")}</Relationships>`;
const pic = (id: string, w: number, h: number, crop = "") =>
  `<p:pic><p:nvPicPr><p:cNvPr id="4" name="Foto" descr="Árbol &gt; casa"/></p:nvPicPr><p:blipFill><a:blip r:embed="${id}"/>${crop}<a:stretch/></p:blipFill><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="${Math.round(w * EMU)}" cy="${Math.round(h * EMU)}"/></a:xfrm></p:spPr></p:pic>`;

/** Una presentación de una diapositiva con lo que se le ponga, y el dibujo que no se toca. */
function deck(slide: string, list: Parameters<typeof rels>[0], media: Record<string, Uint8Array>): Uint8Array {
  const tree: Zippable = {
    "[Content_Types].xml": strToU8(
      `<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="png" ContentType="image/png"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/></Types>`,
    ),
    "ppt/presentation.xml": strToU8(`<p:presentation><p:sldSz cx="${10 * EMU}" cy="${5.625 * EMU}"/></p:presentation>`),
    "ppt/slides/slide1.xml": strToU8(`<p:sld><p:cSld><p:spTree>${slide}</p:spTree></p:cSld></p:sld>`),
    "ppt/slides/_rels/slide1.xml.rels": strToU8(rels(list)),
    "ppt/media/dibujo.emf": new Uint8Array(20_000).fill(3),
  };
  for (const [name, bytes] of Object.entries(media)) tree[`ppt/media/${name}`] = bytes;
  return zipSync(tree, { level: 6 });
}

describe("a qué tamaño se ve cada imagen", () => {
  it("su marco, contando lo recortado y los grupos", () => {
    const uses = drawingUses(
      `<p:spTree>${pic("a", 4, 3)}${pic("b", 2, 3, '<a:srcRect l="25000" r="25000" t="0" b="40%"/>')}` +
        `<p:grpSp><p:grpSpPr><a:xfrm><a:off/><a:ext cx="200" cy="100"/><a:chOff/><a:chExt cx="100" cy="100"/></a:xfrm></p:grpSpPr>` +
        `<p:graphicFrame><p:xfrm><a:ext cx="7" cy="7"/></p:xfrm></p:graphicFrame>${pic("a", 5, 1)}</p:grpSp></p:spTree>`,
    );
    expect(uses.get("a")).toEqual([
      { width: 4, height: 3 },
      { width: 10, height: 1 },
    ]);
    const [b] = uses.get("b") as { width: number; height: number }[];
    expect([b.width, b.height]).toEqual([4, 5]);
  });
  it("sin medida o de fondo, la página entera; en mosaico, no se encoge", () => {
    const uses = drawingUses(
      `<p:cSld><p:bg><p:bgPr><a:blipFill><a:blip r:embed="fondo"/><a:stretch/></a:blipFill></p:bgPr></p:bg><p:spTree>` +
        `<p:pic><p:blipFill><a:blip r:embed="hueco"/></p:blipFill><p:spPr/></p:pic>` +
        `<p:sp><p:spPr><a:xfrm><a:ext cx="${EMU}" cy="${EMU}"/></a:xfrm><a:blipFill><a:blip r:embed="teja"/><a:tile/></a:blipFill></p:spPr></p:sp></p:spTree></p:cSld>`,
    );
    expect(Object.fromEntries(uses)).toEqual({ fondo: ["page"], hueco: ["page"], teja: ["tile"] });
  });
  it("el fondo de una hoja de Excel y el de una página de Word van en mosaico", () => {
    expect(drawingUses('<worksheet><sheetData/><picture r:id="rId1"/></worksheet>').get("rId1")).toEqual(["tile"]);
    const page =
      '<w:background><v:background><v:fill r:id="rId2" o:title="lino" type="tile"/></v:background></w:background>';
    expect(drawingUses(page).get("rId2")).toEqual(["tile"]);
    expect(drawingUses('<v:fill r:id="rId3" type="frame"/>').get("rId3")).toBeUndefined();
  });
  it("en Word manda lo que ocupa en el renglón", () => {
    const uses = drawingUses(
      `<w:drawing><wp:inline><wp:extent cx="${6 * EMU}" cy="${4 * EMU}"/><a:graphic><pic:pic><pic:blipFill><a:blip r:embed="r1"/></pic:blipFill><pic:spPr><a:xfrm><a:ext cx="10" cy="10"/></a:xfrm></pic:spPr></pic:pic></a:graphic></wp:inline></w:drawing>`,
    );
    expect(uses.get("r1")).toEqual([{ width: 6, height: 4 }]);
  });
  it("en LibreOffice, su marco, salvo que esté recortada", () => {
    const uses = odfUses(
      `<style:style style:name="gr1"><style:graphic-properties fo:clip="rect(0cm, 0cm, 0cm, 0cm)"/></style:style><style:style style:name="gr2"><style:graphic-properties fo:clip="rect(1.2cm, 0cm, 0cm, 0cm)"/></style:style>` +
        `<draw:frame draw:style-name="gr1" svg:width="2.54cm" svg:height="72pt"><draw:image xlink:href="Pictures/a.png"/></draw:frame>` +
        `<draw:frame draw:style-name="gr2" svg:width="2.54cm" svg:height="1in"><draw:image xlink:href="./Pictures/b.png"/></draw:frame><draw:fill-image xlink:href="Pictures/c.png"/>`,
    );
    const [a] = uses.get("Pictures/a.png") as { width: number; height: number }[];
    expect([a.width, a.height].map((v) => v.toFixed(6))).toEqual(["1.000000", "1.000000"]);
    expect(uses.get("Pictures/b.png")).toEqual(["page"]);
    expect(uses.get("Pictures/c.png")).toEqual(["tile"]);
  });
  it("cuánto se encoge: por el lado que más píxeles necesita, y nada si casi no sobran", () => {
    const [size, page] = [
      { width: 4000, height: 3000 },
      { width: 10, height: 5 },
    ];
    expect(neededScale(size, [{ width: 4, height: 4 }], page, 150)).toBeCloseTo(0.2);
    expect(neededScale(size, [{ width: 1, height: 1 }, "page"], page, 150)).toBeCloseTo(0.375);
    expect(neededScale(size, [{ width: 24, height: 1 }], page, 150)).toBe(1);
    expect(neededScale(size, [{ width: 1, height: 1 }, "tile"], page, 150)).toBe(1);
    expect(pageInches('<w:pgSz w:w="12240" w:h="15840"/>')).toEqual({ width: 8.5, height: 11 });
    expect(pageInches("<worksheet/>")).toEqual({ width: 11.7, height: 8.3 });
  });
});

describe("el documento", () => {
  it("las fotos se quedan con lo que se ve, una foto en PNG pasa a JPG en todo lo que la nombra y lo demás no cambia", async () => {
    const media = {
      "foto.jpeg": await encoded(1200, 800, "foto", "jpg"),
      "captura.png": await encoded(1200, 800, "foto", "png"),
      "captura.jpg": await encoded(60, 60, "foto", "jpg"),
      "velo.png": await encoded(900, 600, "transparente", "png"),
      "grafico.png": await encoded(1600, 1600, "grafico", "png"),
    };
    const slide = `${pic("r1", 4, 8 / 3)}${pic("r2", 2, 4 / 3)}${pic("r7", 1, 1)}${pic("r3", 3, 2)}${pic("r4", 9, 9)}<a:t>Texto &amp; más</a:t>`;
    const source = deck(
      slide,
      [
        ["r1", "../media/foto.jpeg"],
        ["r2", "../media/captura.png"],
        ["r3", "/ppt/media/velo.png"],
        ["r4", "../media/grafico.png"],
        ["r5", "https://ejemplo.es/media/captura.png", ' TargetMode="External"'],
        ["r6", "../media/captura.jpg"],
        // Office no distingue mayúsculas en estos nombres: es la misma imagen.
        ["r7", "../media/Captura.PNG"],
      ],
      media,
    );
    const res = await run([{ name: "Plan 2026.pptx", bytes: source }]);
    expect(res.outputs.map((o) => [o.name, o.note])).toEqual([["Plan 2026-comprimido.pptx", undefined]]);
    expect(res.outputs[0].mime).toMatch(/presentationml\.presentation$/);
    expect(res.outputs[0].bytes.length).toBeLessThan(source.length / 3);
    const [before, after] = [unzipSync(source), unzipSync(res.outputs[0].bytes)];
    expect(imageSize(after["ppt/media/foto.jpeg"])).toEqual({ width: 600, height: 400 });
    // «captura.jpg» ya existía: la que era PNG toma otro nombre.
    expect(after["ppt/media/captura.png"]).toBeUndefined();
    expect(imageSize(after["ppt/media/captura-2.jpg"])).toEqual({ width: 300, height: 200 });
    expect(after["ppt/media/captura.jpg"]).toEqual(before["ppt/media/captura.jpg"]);
    expect(imageSize(after["ppt/media/velo.png"])).toEqual({ width: 450, height: 300 });
    const now = strFromU8(after["ppt/slides/_rels/slide1.xml.rels"]);
    expect(now).toContain('Id="r2" Type="' + REL + '/image" Target="../media/captura-2.jpg"');
    expect(now).toContain('Id="r7" Type="' + REL + '/image" Target="../media/captura-2.jpg"');
    expect(now).toContain('Target="https://ejemplo.es/media/captura.png" TargetMode="External"');
    expect(now).toContain('Target="/ppt/media/velo.png"');
    expect(strFromU8(after["[Content_Types].xml"])).toContain('<Default Extension="jpg" ContentType="image/jpeg"/>');
    for (const name of ["ppt/presentation.xml", "ppt/slides/slide1.xml", "ppt/media/dibujo.emf"])
      expect(after[name], name).toEqual(before[name]);
    expect(Object.keys(after)[0]).toBe("[Content_Types].xml");
    expect(res.notes[0]).toMatch(/^Plan 2026\.pptx: \d imágenes aligeradas; el texto y el diseño no han cambiado\.$/);
  });

  it("una foto de móvil no se gira: los píxeles y su giro siguen como estaban", async () => {
    const photo = insertExif(await encoded(1200, 800, "foto", "jpg"), orientationOnlyExif(6));
    const res = await run([
      { name: "a.pptx", bytes: deck(pic("r1", 2, 4 / 3), [["r1", "../media/f.jpg"]], { "f.jpg": photo }) },
    ]);
    const out = unzipSync(res.outputs[0].bytes)["ppt/media/f.jpg"];
    expect(imageSize(out)).toEqual({ width: 300, height: 200 });
    expect(exifOrientation(extractExif(out))).toBe(6);
  });

  it("sin pasar las fotos a JPG, siguen en PNG; y para imprimir se quedan con más", async () => {
    const png = await encoded(1200, 800, "foto", "png");
    const file = { name: "a.pptx", bytes: deck(pic("r1", 2, 4 / 3), [["r1", "../media/f.png"]], { "f.png": png }) };
    const size = async (o: Partial<ComprimirOfficeOptions>) =>
      imageSize(unzipSync((await run([file], { fotos_png: false, ...o })).outputs[0].bytes)["ppt/media/f.png"])!.width;
    expect([await size({ nivel: "impresion" }), await size({}), await size({ nivel: "correo" })]).toEqual([
      440, 300, 192,
    ]);
  });

  it("ODT: la imagen cambia en el contenido y en el manifiesto, y «mimetype» sigue el primero y sin comprimir", async () => {
    const png = await encoded(1200, 800, "foto", "png");
    const manifest = `<manifest:manifest><manifest:file-entry manifest:full-path="Pictures/x.png" manifest:media-type="image/png"/></manifest:manifest>`;
    const source = zipSync({
      "content.xml": strToU8(
        `<office:document-content><draw:frame svg:width="2in" svg:height="1.33in"><draw:image xlink:href="Pictures/x.png" draw:mime-type="image/png"/></draw:frame></office:document-content>`,
      ),
      mimetype: strToU8("application/vnd.oasis.opendocument.text"),
      "META-INF/manifest.xml": strToU8(manifest),
      "META-INF/documentsignatures.xml": strToU8("<x/>"),
      "Pictures/x.png": png,
    });
    const res = await run([{ name: "carta.odt", bytes: source }]);
    const { bytes, mime } = res.outputs[0];
    expect(mime).toBe("application/vnd.oasis.opendocument.text");
    // Cabecera local: sin compresión, con el nombre y el tipo a la vista en el byte 38.
    expect(strFromU8(bytes.slice(30, 38))).toBe("mimetype");
    expect(strFromU8(bytes.slice(38, 77))).toBe("application/vnd.oasis.opendocument.text");
    const after = unzipSync(bytes);
    expect(imageSize(after["Pictures/x.jpg"])).toEqual({ width: 300, height: 200 });
    expect(strFromU8(after["content.xml"])).toContain('xlink:href="Pictures/x.jpg" draw:mime-type="image/jpeg"');
    expect(strFromU8(after["META-INF/manifest.xml"])).toBe(
      manifest.replace("x.png", "x.jpg").replace("image/png", "image/jpeg"),
    );
    expect(res.notes.at(-1)).toContain("lleva una firma digital");
  });

  it("si no ahorra, se devuelve el mismo archivo", async () => {
    const bytes = zipSync(
      { "[Content_Types].xml": strToU8("<Types/>"), "word/document.xml": strToU8("<w:document/>") },
      { level: 9 },
    );
    const res = await run([{ name: "a.docx", bytes }]);
    expect(res.outputs[0]).toMatchObject({ name: "a-comprimido.docx", note: "NOT_SMALLER" });
    expect(res.outputs[0].bytes).toEqual(bytes);
  });

  it("una imagen dañada se queda como estaba, y las demás se reducen", async () => {
    const good = await encoded(1200, 800, "foto", "jpg");
    const bad = good.slice(0, 300);
    const padded = new Uint8Array(20_000).fill(9);
    padded.set(bad);
    const res = await run([
      {
        name: "a.pptx",
        bytes: deck(
          pic("r1", 2, 1) + pic("r2", 2, 1),
          [
            ["r1", "../media/a.jpg"],
            ["r2", "../media/b.jpg"],
          ],
          { "a.jpg": padded, "b.jpg": good },
        ),
      },
    ]);
    const after = unzipSync(res.outputs[0].bytes);
    expect(after["ppt/media/a.jpg"]).toEqual(padded);
    expect(after["ppt/media/b.jpg"].length).toBeLessThan(good.length / 2);
  });

  it("con contraseña, de un formato antiguo, dañado o que no cabe: lo dice", async () => {
    const old = new Uint8Array(3000);
    old.set([0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1]);
    const locked = old.slice();
    locked.set(
      [..."EncryptedPackage"].flatMap((c) => [c.charCodeAt(0), 0]),
      1200,
    );
    // Dice ocupar 1,9 GB al abrirse, como una bomba ZIP: se corta sin abrirla.
    const noise = new Uint8Array(2_000_000);
    for (let i = 0; i < noise.length; i += 65_536) crypto.getRandomValues(noise.subarray(i, i + 65_536));
    const huge = zipSync({ "x.bin": noise });
    const central = huge.findIndex(
      (_, i) => huge[i] === 0x50 && huge[i + 1] === 0x4b && huge[i + 2] === 1 && huge[i + 3] === 2,
    );
    huge.set([0, 0, 0, 0x70], central + 24);
    for (const [bytes, detail] of [
      [locked, "office_locked:a.docx"],
      [old, "office_old:a.docx"],
      [strToU8("hola"), "file_damaged:a.docx"],
      [zipSync({ "foto.txt": strToU8("x") }), "file_damaged:a.docx"],
      [huge, "office_big:a.docx"],
    ] as const)
      await expect(run([{ name: "a.docx", bytes }]), detail).rejects.toThrow(detail);
  });
});
