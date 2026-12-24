// D-411: los SVG los pinta el navegador. Aquí, lo que se prepara antes: tamaño, arreglos y cuándo se cae en resvg.
import { describe, expect, it } from "vitest";

import { paintSvg, svgAImagen, type ImageEnv } from "../src/imageconvert";
import type { Decoded, ImageCodec } from "../src/imagetools";
import { sniffImage } from "../src/sniff";
import { dropLinkedImages, finishAnimations, isSvgText, repairSvg, sizedSvg, svgSize, svgText } from "../src/svgpintar";

const NS = 'xmlns="http://www.w3.org/2000/svg"';
const enc = (text: string) => new TextEncoder().encode(text);

describe("el tamaño que dice el dibujo", () => {
  it.each([
    [`<svg ${NS} width="120" height="80"/>`, 120, 80],
    [`<svg ${NS} width="210mm" height="297mm"/>`, 793.7, 1122.52],
    [`<svg ${NS} width="1in" height="72pt"/>`, 96, 96],
    [`<svg ${NS} width="100%" height="100%" viewBox="0 0 640 480"/>`, 640, 480],
    [`<svg ${NS} viewBox="0,0,24,24"/>`, 24, 24],
    [`<svg ${NS} width="300" viewBox="0 0 100 50"/>`, 300, 150],
    [`<svg ${NS} height="300" viewBox="0 0 100 50"/>`, 600, 300],
    [`<svg ${NS} width="10" height="10" style="width:250px;height:125px;background:#fff"/>`, 250, 125],
    [`<svg ${NS} width="100%" style="max-width: 512.5px;" viewBox="-8 -8 512.5 100"/>`, 512.5, 100],
  ])("%s", (svg, width, height) => {
    const size = svgSize(svg)!;
    expect(size.width).toBeCloseTo(width, 1);
    expect(size.height).toBeCloseTo(height, 1);
  });

  it("sin medidas ni viewBox no se sabe (lo mide resvg)", () => {
    for (const svg of [
      `<svg ${NS}/>`,
      `<svg ${NS} width="100"/>`,
      `<svg ${NS} viewBox="0 0 0 10"/>`,
      "<html/>",
      "hola",
    ])
      expect(svgSize(svg)).toBeNull();
  });

  it("lo que haya delante de la raíz no estorba", () => {
    const illustrator = `\uFEFF<?xml version="1.0" encoding="utf-8"?>\n<!-- <svg width="1" height="1"> de ejemplo -->
      <!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "x.dtd" [ <!ENTITY ns_svg "http://www.w3.org/2000/svg"> <!ENTITY a "b"> ]>
      <svg xmlns="&ns_svg;" width="40" height="20"></svg>`;
    expect(svgSize(illustrator)).toEqual({ width: 40, height: 20 });
    expect(isSvgText(illustrator)).toBe(true);
    // Un comentario largo (una licencia) dejaba el <svg fuera de lo que se miraba, y el archivo se rechazaba.
    expect(sniffImage(enc(`<?xml version="1.0"?><!--${"licencia ".repeat(900)}--><svg ${NS}/>`))).toBe("svg");
    expect(sniffImage(enc('<svg:svg xmlns:svg="http://www.w3.org/2000/svg"/>'))).toBe("svg");
    expect(sniffImage(enc("<html><body>nada</body></html>"))).toBeNull();
  });
});

describe("lo que se arregla para poder abrirlo como imagen", () => {
  it("declara lo que falta: copiado de una página viene sin espacios de nombres", () => {
    const out = repairSvg(
      '<svg viewBox="0 0 1 1"><use xlink:href="#a"/><g inkscape:label="x"/><title>a: b</title></svg>',
    );
    expect(out).toContain(
      `<svg ${NS} xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:inkscape="urn:x-inkscape" viewBox`,
    );
    const fine = `<svg ${NS} xmlns:xlink="http://www.w3.org/1999/xlink"><use xlink:href="#a"/></svg>`;
    expect(repairSvg(fine)).toBe(fine);
    expect(repairSvg("<svg:svg><svg:g/></svg:svg>")).toBe(
      '<svg:svg xmlns:svg="http://www.w3.org/2000/svg"><svg:g/></svg:svg>',
    );
  });

  it("entidades de HTML y «&» sueltos, sin tocar CDATA, comentarios ni las propias del archivo", () => {
    const text = `<!DOCTYPE svg [<!ENTITY mia "x">]><svg ${NS}><style><![CDATA[a&b]]></style><!-- c&d -->
      <a href="x?a=1&b=2"><text>1&nbsp;&euro; &amp; &#241; &mia; &rara; R&D</text></a></svg>`;
    const out = repairSvg(text);
    expect(out).toContain("<![CDATA[a&b]]>");
    expect(out).toContain("<!-- c&d -->");
    expect(out).toContain('href="x?a=1&amp;b=2"');
    expect(out).toContain("1&#160;&#8364; &amp; &#241; &mia; &amp;rara; R&amp;D");
  });

  it("se lee en su codificación, y la declaración se quita porque ya no es verdad", () => {
    const latin1 = Uint8Array.from(
      `<?xml version="1.0" encoding="ISO-8859-1"?><svg ${NS}><text>\xF1</text></svg>`,
      (c) => c.charCodeAt(0),
    );
    expect(repairSvg(svgText(latin1))).toBe(`<svg ${NS}><text>ñ</text></svg>`);
    const utf16 = new Uint8Array([0xff, 0xfe, ...Array.from("<svg/>", (c) => [c.charCodeAt(0), 0]).flat()]);
    expect(svgText(utf16)).toContain("<svg/>");
    expect(sniffImage(utf16)).toBe("svg");
    // Declara UTF-16 y está en UTF-8: pasa al guardarlo con otro programa sin tocar la primera línea.
    expect(svgText(enc('<?xml version="1.0" encoding="UTF-16"?><svg>ñ</svg>'))).toContain("<svg>ñ</svg>");
  });

  it("las imágenes enlazadas se quitan; las incrustadas y las referencias internas, no", () => {
    expect(
      dropLinkedImages(
        `<image x="1" xlink:href="https://a.b/c.png?d>e" width="5"/><image href='C:\\foto.jpg'></image><feImage href="#r"/><image href="data:image/png;base64,AA"/><a href="https://a.b"/>`,
      ),
    ).toBe(
      `<image x="1" width="5"/><image></image><feImage href="#r"/><image href="data:image/png;base64,AA"/><a href="https://a.b"/>`,
    );
  });

  it("lo animado, como queda al acabar; lo que se repite o espera un clic, sin animar", () => {
    const rect = (inside: string) => `<svg ${NS}><rect width="5">${inside}</rect></svg>`;
    expect(finishAnimations(rect('<animate attributeName="x" to="9" begin="a.end" dur="2s" fill="freeze"/>')).svg).toBe(
      rect('<animate begin="-999.999s" dur="1000s" attributeName="x" to="9" fill="freeze"/>'),
    );
    expect(finishAnimations(rect('<set attributeName="x" to="9" begin="3s"></set>')).svg).toBe(
      rect('<set begin="0s" attributeName="x" to="9"></set>'),
    );
    for (const gone of [
      '<animate attributeName="x" to="9" dur="2s"/>',
      '<animate attributeName="x" to="9" dur="2s" repeatCount="indefinite" fill="freeze"/>',
      '<set attributeName="x" to="9" begin="click" fill="freeze"></set>',
      '<animateMotion dur="2s"><mpath href="#p"/></animateMotion>',
    ])
      expect(finishAnimations(rect(gone))).toEqual({ svg: rect(""), css: "" });
    const css = `<svg ${NS}><style>@keyframes f{to{opacity:1}}.a{opacity:0;animation:f 1s forwards}</style></svg>`;
    expect(finishAnimations(css).svg).toBe(css);
    expect(finishAnimations(css).css).toContain("animation-delay:-3600s");
  });

  it("la raíz lleva el tamaño pedido y se escala entera", () => {
    const out = sizedSvg(
      `<svg ${NS} width="100%" height='50' style="max-width:100px;color:red;width:9px"><g/></svg>`,
      { width: 100, height: 50 },
      400,
      200,
      "text{fill:red}",
    );
    expect(out).toBe(
      `<svg ${NS} style="color:red" viewBox="0 0 100 50" width="400" height="200"><style>text{fill:red}</style><g/></svg>`,
    );
    expect(sizedSvg(`<svg ${NS} viewBox="0 0 2 1"/>`, { width: 2, height: 1 }, 20, 10)).toBe(
      `<svg ${NS} viewBox="0 0 2 1" width="20" height="10"/>`,
    );
  });
});

describe("quién pinta", () => {
  const env = (paint: ImageCodec["paintSvg"]) => {
    const calls: { width: number; height: number; svg: string; background?: string }[] = [];
    const codec: ImageCodec = {
      decode: async () => {
        throw new Error("no se decodifica");
      },
      encode: async (img) => enc(`${img.width}x${img.height}`),
      paintSvg: async (svg, width, height, background) => {
        calls.push({ svg, width, height, background });
        return paint!(svg, width, height, background);
      },
    };
    return { env: { codec, locale: "es" } as ImageEnv, calls };
  };
  const ok = async (_: string, width: number, height: number): Promise<Decoded> => ({ width, height, source: null });

  it("el navegador, ya al tamaño final y con el fondo del JPG", async () => {
    const { env: e, calls } = env(ok);
    const file = { name: "logo.svg", bytes: enc(`<svg ${NS} width="100" height="33.4"><text>中国</text></svg>`) };
    const res = await svgAImagen([file], { tamano: "ancho", ancho: 1000, fondo: "#FF0000" }, "jpg", e);
    expect(calls[0]).toMatchObject({ width: 1000, height: 334, background: "#FF0000" });
    expect(new TextDecoder().decode(res.outputs[0].bytes)).toBe("1000x334");
    expect(res.notes).toEqual([]);
    await expect(paintSvg(e, file, { mode: "zoom", value: 200 })).rejects.toMatchObject({
      code: "LIMIT_EXCEEDED",
    });
  });

  it("si no puede, se intenta con resvg", async () => {
    const { env: e, calls } = env(async () => null);
    await expect(
      paintSvg(e, { name: "a.svg", bytes: enc(`<svg ${NS} width="1" height="1"/>`) }, { mode: "original" }),
    ).rejects.toThrow("WebAssembly");
    expect(calls).toHaveLength(1);
  });
});
