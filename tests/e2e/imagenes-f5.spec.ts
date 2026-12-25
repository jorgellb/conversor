import { readFileSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";
import { unzipSync } from "fflate";
import { GIFEncoder } from "gifenc";
import UTIF from "utif2";

import { frames, readGif } from "../../packages/client-tools/src/gif";
import { WEBP_PHOTO } from "../../packages/client-tools/test/images.fixture";
import { GIF_ANIM, JPEG_GPS, PNG_GPS, TIFF_2P } from "../../packages/client-tools/test/images-f5.fixture";
import { downloadFrom } from "./descargar";

// Imágenes de F5 (7.11 y A.10): jSquash, el SVG pintado por el navegador y los codificadores propios dentro del Web Worker.
const b64 = (s: string) => Buffer.from(s, "base64");
const latin1 = (b: Uint8Array) => Buffer.from(b).toString("latin1");

function watchUploads(page: Page): string[] {
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() !== "GET" && r.method() !== "HEAD" && !r.url().includes("/api/auth/")) sent.push(r.url());
  });
  return sent;
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) =>
      console.error(`CSP ${e.violatedDirective} ${e.blockedURI}`),
    );
  });
  page.on("console", (m) => {
    if (m.type() === "error" && m.text().startsWith("CSP")) throw new Error(m.text());
  });
});

async function run(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Empezar", exact: true }).click();
  await expect(page.getByRole("region", { name: "Resultado" })).toBeVisible({ timeout: 60_000 });
}

async function download(page: Page, name: string | RegExp): Promise<Buffer> {
  const link = page.getByRole("link", { name }).first();
  return readFileSync(await (await downloadFrom(page, link)).path());
}

/** Dimensiones de la imagen según el decodificador del propio navegador. */
async function decodedSize(page: Page, bytes: Buffer, type: string): Promise<[number, number]> {
  return page.evaluate(
    async ({ data, mime }) => {
      const bin = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
      const bmp = await createImageBitmap(new Blob([bin], { type: mime }));
      return [bmp.width, bmp.height] as [number, number];
    },
    { data: bytes.toString("base64"), mime: type },
  );
}

test("convertir-imagen: de PNG con transparencia a AVIF, WEBP, GIF, BMP, TIFF e ICO sin subir nada", async ({
  page,
}) => {
  const sent = watchUploads(page);
  await page.goto("/es/convertir-imagen");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: b64(PNG_GPS) });
  const expected: Record<string, [string, string, (b: Buffer) => boolean]> = {
    avif: ["logo.avif", "image/avif", (b) => latin1(b.subarray(4, 12)) === "ftypavif"],
    webp: [
      "logo.webp",
      "image/webp",
      (b) => latin1(b.subarray(0, 4)) === "RIFF" && latin1(b.subarray(8, 12)) === "WEBP",
    ],
    gif: ["logo.gif", "image/gif", (b) => latin1(b.subarray(0, 6)) === "GIF89a"],
    bmp: ["logo.bmp", "image/bmp", (b) => latin1(b.subarray(0, 2)) === "BM"],
    ico: ["logo.ico", "image/x-icon", (b) => b.readUInt16LE(2) === 1 && b.readUInt16LE(4) === 4],
  };
  for (const [format, [name, mime, check]] of Object.entries(expected)) {
    await page.getByLabel("Convertir a").selectOption(format);
    await run(page);
    const bytes = await download(page, new RegExp(`Descargar · ${name.replace(".", "\\.")}`));
    expect(check(bytes), format).toBe(true);
    if (format !== "ico") expect(await decodedSize(page, bytes, mime)).toEqual([40, 30]);
  }
  await page.getByLabel("Convertir a").selectOption("tiff");
  await run(page);
  const tiff = await download(page, /logo\.tiff/);
  const buf = tiff.buffer.slice(tiff.byteOffset, tiff.byteOffset + tiff.byteLength);
  const [ifd] = UTIF.decode(buf);
  UTIF.decodeImage(buf, ifd);
  expect([ifd.width, ifd.height, ifd.t259]).toEqual([40, 30, [5]]);
  expect(sent).toEqual([]);
});

test("tiff-a-jpg: un JPG por página y ZIP; gif-a-png avisa de la animación", async ({ page }) => {
  await page.goto("/es/tiff-a-jpg");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "escaneo.tif", mimeType: "image/tiff", buffer: b64(TIFF_2P) });
  await run(page);
  const zip = unzipSync(await download(page, /Descargar todo/));
  expect(Object.keys(zip)).toEqual(["escaneo-p1.jpg", "escaneo-p2.jpg"]);
  expect(await decodedSize(page, Buffer.from(zip["escaneo-p2.jpg"]), "image/jpeg")).toEqual([16, 8]);

  await page.goto("/es/gif-a-png");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "anim.gif", mimeType: "image/gif", buffer: b64(GIF_ANIM) });
  await run(page);
  await expect(page.getByText("anim.gif: era una animación; se ha convertido solo el primer fotograma.")).toBeVisible();
  expect(await decodedSize(page, await download(page, /anim\.png/), "image/png")).toEqual([10, 10]);
});

/** Un círculo que cruza la imagen sobre fondo transparente, en ocho fotogramas de 100 ms. */
function animatedGif(): Buffer {
  const [width, height] = [160, 120];
  const gif = GIFEncoder();
  for (let f = 0; f < 8; f += 1) {
    const index = Uint8Array.from({ length: width * height }, (_, i) => {
      const d = Math.hypot((i % width) - 30 - f * 14, Math.floor(i / width) - 60);
      return d < 24 ? 1 + ((i + f) % 2) : 0;
    });
    const palette = [
      [0, 0, 0],
      [200, 30, 40],
      [204, 33, 42],
      [0, 0, 0],
    ];
    gif.writeFrame(index, width, height, {
      ...(f === 0 && { palette, repeat: 0 }),
      delay: 100,
      dispose: 2,
      transparent: true,
      transparentIndex: 0,
    });
  }
  gif.finish();
  return Buffer.from(gif.bytes());
}

test("un GIF animado se comprime y cambia de tamaño sin dejar de moverse (D-433)", async ({ page }) => {
  const source = animatedGif();
  const film = (bytes: Uint8Array) =>
    Array.from(frames(bytes, readGif(bytes)), ({ pixels, delay }) => ({ pixels: pixels.slice(), delay }));
  await page.goto("/es/comprimir-imagen");
  await page.locator('input[type="file"]').setInputFiles({ name: "bola.gif", mimeType: "image/gif", buffer: source });
  await expect(page.locator(".live-image")).toHaveAttribute("data-live-preview", "ready", { timeout: 30_000 });
  await run(page);
  const light = await download(page, /bola-comprimida\.gif/);
  expect(light.length).toBeLessThan(source.length / 2);
  expect(film(light).map((f) => f.delay)).toEqual(Array(8).fill(10));

  await page.goto("/es/redimensionar-imagen");
  await page.locator('input[type="file"]').setInputFiles({ name: "bola.gif", mimeType: "image/gif", buffer: source });
  await run(page);
  const half = await download(page, /bola-80x60\.gif/);
  expect([readGif(half).width, readGif(half).height, readGif(half).loops]).toEqual([80, 60, 0]);
  const shown = film(half);
  expect(shown).toHaveLength(8);
  shown.forEach(({ pixels }, f) => {
    const [r, g, b, a] = new Uint8Array(pixels.buffer, (30 * 80 + 15 + f * 7) * 4, 4);
    expect(a).toBe(255);
    expect(Math.abs(r - 202) + Math.abs(g - 31) + Math.abs(b - 41), `${f}: ${[r, g, b]}`).toBeLessThan(20);
    // Por donde ya ha pasado no queda rastro.
    if (f > 3) expect(pixels[30 * 80 + 15 + (f - 4) * 7] >>> 24, `${f}`).toBe(0);
  });
});

test("una foto WEBP entra en el PDF como JPG y dice en qué se ha convertido (D-434)", async ({ page }) => {
  await page.goto("/es/webp-a-pdf");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "foto.webp", mimeType: "image/webp", buffer: b64(WEBP_PHOTO) });
  await run(page);
  await expect(page.getByText("Las fotos WEBP se han guardado como JPG de alta calidad")).toBeVisible();
  const pdf = latin1(await download(page, /foto\.pdf/));
  expect(pdf).toContain("/DCTDecode");
  expect(pdf).toContain("/Width 48");
});

test("tiff-a-jpg con un TIFF de imprenta en CMYK: sus colores, en el navegador de verdad (D-375)", async ({ page }) => {
  // Fallaba siempre: la biblioteca usaba `window`, que no existe en un Web Worker.
  await page.goto("/es/tiff-a-jpg");
  await page.locator('input[type="file"]').setInputFiles({
    name: "folleto.tif",
    mimeType: "image/tiff",
    buffer: readFileSync("packages/client-tools/test/fixtures/cmyk-jpeg.tif"),
  });
  await run(page);
  const jpg = await download(page, /folleto\.jpg/);
  const [cyan, magenta, yellow, white] = await page.evaluate(async (data) => {
    const bin = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    const bmp = await createImageBitmap(new Blob([bin], { type: "image/jpeg" }));
    const c = new OffscreenCanvas(bmp.width, bmp.height).getContext("2d")!;
    c.drawImage(bmp, 0, 0);
    return [
      [8, 8],
      [24, 8],
      [8, 24],
      [24, 24],
    ].map(([x, y]) => Array.from(c.getImageData(x, y, 1, 1).data.subarray(0, 3)));
  }, jpg.toString("base64"));
  expect(cyan[2] - cyan[0], `${cyan}`).toBeGreaterThan(120);
  expect(magenta[0] - magenta[1], `${magenta}`).toBeGreaterThan(120);
  expect(yellow[0] - yellow[2], `${yellow}`).toBeGreaterThan(120);
  expect(Math.min(...white), `${white}`).toBeGreaterThan(245);
});

test("svg-a-png al doble con texto y svg-a-jpg con ancho personalizado", async ({ page }) => {
  const svg = Buffer.from(
    '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="40"><text x="4" y="28" font-size="24" font-family="Helvetica">Año</text></svg>',
  );
  await page.goto("/es/svg-a-png");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "rotulo.svg", mimeType: "image/svg+xml", buffer: svg });
  await page.getByLabel("Tamaño", { exact: true }).selectOption("2x");
  await run(page);
  const png = await download(page, /rotulo\.png/);
  expect(await decodedSize(page, png, "image/png")).toEqual([240, 80]);
  // Hay texto pintado: píxeles opacos.
  const opaque = await page.evaluate(async (data) => {
    const bin = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
    const bmp = await createImageBitmap(new Blob([bin], { type: "image/png" }));
    const c = new OffscreenCanvas(bmp.width, bmp.height).getContext("2d")!;
    c.drawImage(bmp, 0, 0);
    const d = c.getImageData(0, 0, bmp.width, bmp.height).data;
    let n = 0;
    for (let i = 3; i < d.length; i += 4) if (d[i] > 200) n += 1;
    return n;
  }, png.toString("base64"));
  expect(opaque).toBeGreaterThan(300);

  await page.goto("/es/svg-a-jpg");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "rotulo.svg", mimeType: "image/svg+xml", buffer: svg });
  await page.getByLabel("Tamaño", { exact: true }).selectOption("ancho");
  await page.getByLabel("Ancho (px, se mantiene la proporción)").fill("600");
  await run(page);
  expect(await decodedSize(page, await download(page, /rotulo\.jpg/), "image/jpeg")).toEqual([600, 200]);
});

/** Los píxeles RGBA de la imagen. */
async function pixelsOf(page: Page, bytes: Buffer): Promise<{ width: number; at(x: number, y: number): number[] }> {
  const { width, data } = await page.evaluate(async (b) => {
    const bmp = await createImageBitmap(new Blob([Uint8Array.from(atob(b), (c) => c.charCodeAt(0))]));
    const c = new OffscreenCanvas(bmp.width, bmp.height).getContext("2d")!;
    c.drawImage(bmp, 0, 0);
    return { width: bmp.width, data: Array.from(c.getImageData(0, 0, bmp.width, bmp.height).data) };
  }, bytes.toString("base64"));
  return { width, at: (x, y) => data.slice((y * width + x) * 4, (y * width + x) * 4 + 4) };
}

test("svg-a-png: lo pinta el navegador, con chino, emojis, HTML dentro y SVG copiados de una página (D-411)", async ({
  page,
}) => {
  const outside: string[] = [];
  page.on("request", (r) => /ejemplo\.invalid/.test(r.url()) && outside.push(r.url()));
  const NS = 'xmlns="http://www.w3.org/2000/svg"';
  const drawings: Record<string, string> = {
    chino: `<svg ${NS} width="100" height="50" font-size="40" font-family="Arial"><text x="5" y="40">永</text><text x="55" y="40">龍</text></svg>`,
    emoji: `<svg ${NS} width="100" height="50" font-size="40"><text y="40">😀</text><text x="50" y="40">🎂</text></svg>`,
    copiado:
      '<svg viewBox="0 0 50 50"><title>A&nbsp;B & C</title><rect id="r" width="50" height="50" fill="#008000"/></svg>',
    html: `<svg ${NS} width="50" height="50"><foreignObject width="50" height="50"><div xmlns="http://www.w3.org/1999/xhtml" style="width:50px;height:50px;background:#0000ff"></div></foreignObject></svg>`,
    animado: `<svg ${NS} width="50" height="50"><style>@keyframes f{to{opacity:1}}.a{opacity:0;animation:f 1s 1s forwards}</style><rect class="a" width="50" height="50" fill="#008000"/></svg>`,
    smil: `<svg ${NS} width="50" height="50"><rect width="50" height="50" fill="#008000" opacity="0"><animate attributeName="opacity" to="1" begin="1s" dur="2s" fill="freeze"/></rect></svg>`,
    enlazado: `<svg ${NS} width="50" height="50"><rect width="50" height="50" fill="red"/><image href="https://ejemplo.invalid/x.png" width="50" height="50"/></svg>`,
  };
  await page.goto("/es/svg-a-png");
  await page.locator('input[type="file"]').setInputFiles(
    Object.entries(drawings).map(([name, svg]) => ({
      name: `${name}.svg`,
      mimeType: "image/svg+xml",
      buffer: Buffer.from(svg),
    })),
  );
  await run(page);
  const result = async (name: string) => pixelsOf(page, await download(page, new RegExp(`${name}\\.png`)));

  // Con una letra que no los trae, los dos caracteres salían como el mismo cuadradito. (El color del emoji depende de las letras
  // del equipo: en la CI, WebKit toma uno en blanco y negro.)
  for (const name of ["chino", "emoji"]) {
    const drawn = await result(name);
    let different = 0;
    for (let y = 0; y < 50; y += 1)
      for (let x = 0; x < 50; x += 1) {
        const [one, other] = [drawn.at(x, y), drawn.at(x + 50, y)];
        if (one.some((v, i) => Math.abs(v - other[i]) > 100)) different += 1;
      }
    expect(different, name).toBeGreaterThan(80);
  }

  // Los dos últimos entran con una animación: salen como quedan al acabar, no vacíos.
  for (const name of ["copiado", "animado", "smil"])
    expect((await result(name)).at(25, 25), name).toEqual([0, 128, 0, 255]);
  const notes = page.getByRole("region", { name: "Resultado" });
  expect((await result("html")).at(25, 25)).toEqual([0, 0, 255, 255]);
  expect((await result("enlazado")).at(25, 25)).toEqual([255, 0, 0, 255]);
  await expect(notes).toContainText("enlazado.svg: enlaza imágenes externas");
  expect(outside).toEqual([]);
});

test("svg-a-png: un SVG roto dice cuál es, y si rompe el motor de reserva el siguiente se convierte (D-411)", async ({
  page,
}) => {
  await page.goto("/es/svg-a-png");
  const send = (name: string, text: string) =>
    page.locator('input[type="file"]').setInputFiles({ name, mimeType: "image/svg+xml", buffer: Buffer.from(text) });
  const start = page.getByRole("button", { name: "Empezar", exact: true });
  const fails = async (name: string) => {
    await start.click();
    await expect(page.getByRole("alert").filter({ hasText: name })).toBeVisible({ timeout: 60_000 });
  };
  const NS = 'xmlns="http://www.w3.org/2000/svg"';
  await send("roto.svg", `<svg ${NS} width="10" height="10"><rect width="5"</svg>`);
  await fails("roto.svg");
  // Sin medidas ni viewBox lo tiene que pintar resvg, y un motivo que se rellena consigo mismo lo tumba por dentro.
  const loop = `<svg ${NS}><g fill="url(#p)"><pattern id="p" patternUnits="userSpaceOnUse" width="40" height="40"><rect width="20" height="20"/></pattern><rect x="20" y="20" width="160" height="160"/></g></svg>`;
  await page.reload();
  await send("bucle.svg", loop);
  await fails("bucle.svg");
  // Sin recargar la página: el siguiente ya va a otro worker.
  await page
    .getByRole("button", { name: /^Quitar/ })
    .first()
    .click();
  await send("bien.svg", `<svg ${NS}><rect width="60" height="60" fill="#008000"/></svg>`);
  await run(page);
  expect((await pixelsOf(page, await download(page, /bien\.png/))).at(20, 20)).toEqual([0, 128, 0, 255]);
});

test("crear-favicon desde SVG: código HTML para copiar y ZIP con todo", async ({ page }) => {
  const sent = watchUploads(page);
  await page.goto("/es/crear-favicon");
  const svg = Buffer.from(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="5" fill="#0a7"/></svg>',
  );
  await page.locator('input[type="file"]').setInputFiles({ name: "marca.svg", mimeType: "image/svg+xml", buffer: svg });
  await page.getByLabel("Nombre del sitio (para el manifiesto)").fill("Producto Demo");
  await run(page);
  await expect(page.locator("code").first()).toContainText('<link rel="icon" href="/icon.svg" type="image/svg+xml">');
  const zip = unzipSync(await download(page, /Descargar todo/));
  expect(Object.keys(zip).sort()).toEqual([
    "apple-touch-icon.png",
    "codigo-html.txt",
    "favicon.ico",
    "icon-192.png",
    "icon-512.png",
    "icon-mask.png",
    "icon.svg",
    "manifest.webmanifest",
  ]);
  expect(JSON.parse(Buffer.from(zip["manifest.webmanifest"]).toString()).name).toBe("Producto Demo");
  expect(await decodedSize(page, Buffer.from(zip["apple-touch-icon.png"]), "image/png")).toEqual([180, 180]);
  expect(await decodedSize(page, Buffer.from(zip["favicon.ico"]), "image/x-icon")).toEqual([48, 48]);
  expect(sent).toEqual([]);
});

test("quitar-metadatos-foto e imagen-a-base64", async ({ page }) => {
  await page.goto("/es/quitar-metadatos-foto");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "viaje.jpg", mimeType: "image/jpeg", buffer: b64(JPEG_GPS) });
  await run(page);
  await expect(page.getByText(/^Quitado: EXIF, ubicación GPS, XMP, comentarios/)).toBeVisible();
  const clean = await download(page, /viaje-sin-metadatos\.jpg/);
  for (const secret of ["Camara de prueba", "Autor Demo", "comentario privado", "+40.4168"])
    expect(latin1(clean)).not.toContain(secret);
  // Sigue siendo la misma foto, en vertical por la orientación conservada.
  expect(await decodedSize(page, clean, "image/jpeg")).toEqual([48, 64]);

  // Un HEIC del móvil sale en HEIC, sin pasar por ningún decodificador (D-430).
  await page.goto("/es/quitar-metadatos-foto");
  await page.locator('input[type="file"]').setInputFiles("tests/fixtures/movil.heic");
  await run(page);
  await expect(page.getByText(/^Quitado: EXIF/)).toBeVisible();
  const heic = await download(page, /movil-sin-metadatos\.heic/);
  expect(latin1(heic.subarray(4, 12))).toBe("ftypheic");

  await page.goto("/en/image-to-base64");
  await page
    .locator('input[type="file"]')
    .setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: b64(PNG_GPS) });
  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page.locator("code").first()).toHaveText(`data:image/png;base64,${PNG_GPS}`, { timeout: 30_000 });
});
