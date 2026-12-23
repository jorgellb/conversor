// Página sin conexión del service worker (D-308): idioma de la dirección, páginas guardadas de ese idioma y textos a salvo.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import vm from "node:vm";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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

describe("la página sin conexión se carga sola (D-361)", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  /** Ejecuta el script de la página con una red de mentira. */
  async function open(net: { onLine: boolean; health: () => Promise<{ ok: boolean }> }) {
    const { html } = await load({})("/es/comprimir-pdf");
    const listeners: Record<string, () => void> = {};
    const reload = vi.fn();
    const fetch = vi.fn(net.health);
    const context = vm.createContext({
      addEventListener: (name: string, fn: () => void) => (listeners[name] = fn),
      navigator: net,
      location: { reload },
      fetch,
      setTimeout,
      clearTimeout,
      Math,
    });
    vm.runInContext(/<script>([\s\S]*)<\/script>/.exec(html)![1], context);
    return { listeners, reload, fetch };
  }
  const down = () => Promise.reject(new TypeError("Failed to fetch"));

  it("si el primer intento al volver la red falla, sigue probando", async () => {
    const net = { onLine: false, health: down as () => Promise<{ ok: boolean }> };
    let answer = down as () => Promise<{ ok: boolean }>;
    net.health = () => answer();
    const { listeners, reload } = await open(net);
    net.onLine = true;
    listeners.online();
    await vi.advanceTimersByTimeAsync(0);
    expect(reload).not.toHaveBeenCalled();
    answer = () => Promise.resolve({ ok: true });
    await vi.advanceTimersByTimeAsync(2000);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("con el servidor caído (sin «online») prueba cada vez menos, y un 502 no cuenta como vuelto", async () => {
    const { reload, fetch } = await open({ onLine: true, health: () => Promise.resolve({ ok: false }) });
    await vi.advanceTimersByTimeAsync(1999);
    expect(fetch).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(5 * 60_000);
    expect(reload).not.toHaveBeenCalled();
    expect(fetch.mock.calls.length).toBeGreaterThan(8);
    expect(fetch.mock.calls.length).toBeLessThan(16);
  });

  it("sin red no pregunta, y no corta el clic en una página guardada", async () => {
    const net = { onLine: false, health: () => Promise.resolve({ ok: true }) };
    const { listeners, reload, fetch } = await open(net);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(fetch).not.toHaveBeenCalled();
    listeners.online(); // el «online» falso de Chromium, con onLine aún en false
    listeners.beforeunload();
    net.onLine = true;
    listeners.online();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(reload).not.toHaveBeenCalled();
  });
});
