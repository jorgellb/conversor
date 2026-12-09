// Página sin conexión del service worker (D-308): idioma de la dirección, páginas guardadas de ese idioma y textos a salvo.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import vm from "node:vm";
import { describe, expect, it } from "vitest";

const SOURCE = readFileSync(join(__dirname, "../public/sw.js"), "utf8");

type Saved = Record<string, { html?: string; type?: string }>;

/** Carga sw.js con una caché falsa y devuelve su `offline(url)`. */
function load(saved: Saved, language = "es-ES") {
  const entries = Object.entries(saved).map(([path, v]) => ({
    key: { url: `https://web.test${path}` },
    res: () => new Response(v.html ?? "", { headers: { "content-type": v.type ?? "text/html; charset=utf-8" } }),
  }));
  const cache = {
    keys: async () => entries.map((e) => e.key),
    match: async (key: { url: string }) => entries.find((e) => e.key.url === key.url)?.res(),
  };
  const context = vm.createContext({
    self: { addEventListener: () => undefined, navigator: { language }, location: { origin: "https://web.test" } },
    caches: { open: async () => cache },
    URL,
    Response,
    Map,
    String,
    Number,
  });
  vm.runInContext(SOURCE, context);
  return async (path: string) => {
    const res: Response = await context.offline(new URL(`https://web.test${path}`));
    return { status: res.status, type: res.headers.get("content-type"), html: await res.text() };
  };
}

const page = (title: string) => ({
  html: `<!doctype html><html><head><title>${title}</title></head><body></body></html>`,
});

describe("página sin conexión", () => {
  it("en inglés, con las guardadas en inglés, la portada primero y sin el nombre de la web", async () => {
    const offline = load({
      "/en/pdf-to-jpg": page("PDF to JPG | Producto Demo"),
      "/es/pdf-a-jpg": page("PDF a JPG | Producto Demo"),
      "/en": page("Free PDF tools | Producto Demo"),
      "/en/merge-pdf": page("Merge PDF | Producto Demo"),
      "/_next/static/chunks/a.js": { html: "x", type: "application/javascript" },
    });
    const { status, type, html } = await offline("/en/compress-pdf");
    expect(status).toBe(503);
    expect(type).toContain("text/html");
    expect(html).toContain('<html lang="en"');
    expect(html).toContain("<h1>You're offline</h1>");
    expect(html).toContain('<a class="retry" href="/en/compress-pdf">Try again</a>');
    const links = [...html.matchAll(/<li><a href="([^"]+)">([^<]+)<\/a><\/li>/g)].map((m) => [m[1], m[2]]);
    expect(links).toEqual([
      ["/en", "Home"],
      ["/en/merge-pdf", "Merge PDF"],
      ["/en/pdf-to-jpg", "PDF to JPG"],
    ]);
  });

  it("sin guardadas en ese idioma no ofrece la lista", async () => {
    const { html } = await load({ "/en/pdf-to-jpg": page("PDF to JPG | X") })("/es/comprimir-pdf");
    expect(html).toContain("<h1>Sin conexión</h1>");
    expect(html).not.toContain("Páginas guardadas");
  });

  it("no se enlaza a sí misma", async () => {
    const { html } = await load({ "/es/unir-pdf": page("Unir PDF | X") })("/es/unir-pdf?desde=menu");
    expect(html).not.toContain("<li>");
    expect(html).toContain('href="/es/unir-pdf?desde=menu"');
  });

  it("los títulos y la dirección no pueden meter HTML", async () => {
    const { html } = await load({
      "/es/x": page("Word &amp; PDF &lt;script&gt;alert(1)&lt;/script&gt; &#9733; &#99999999; | X"),
    })('/es/y?a="><script>');
    expect(html).toContain('<li><a href="/es/x">Word &amp; PDF &lt;script&gt;alert(1)&lt;/script&gt; ★</a></li>');
    expect(html).toContain('href="/es/y?a=%22%3E%3Cscript%3E"');
    expect(html.match(/<script>/g)).toHaveLength(1);
  });

  it("en la raíz elige el idioma del navegador, con el español por defecto", async () => {
    expect((await load({}, "en-GB")("/")).html).toContain('<html lang="en"');
    expect((await load({}, "fr-FR")("/")).html).toContain('<html lang="es"');
  });
});
