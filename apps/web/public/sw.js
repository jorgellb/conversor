// Service worker (8.3): las herramientas de navegador siguen funcionando sin conexión una vez usadas.
const CACHE = "conversor-v5";
// El WebAssembly (/codecs/, con el resumen del contenido en el nombre) y las fuentes se guardan la primera vez que se usan: la
// Noto que iba aquí eran 316 KB en la primera visita a cualquier página (D-287).
const PRECACHE = ["/icon.svg"];
// Cada despliegue deja sus archivos de /_next/static: se quitan los más antiguos, pero no los códecs ni las fuentes.
const MAX_ENTRIES = 400;
// Lo compartido con la app instalada, hasta que convertir-archivo lo recoge (D-310). No se borra al cambiar de versión:
// Chromium busca una nueva al abrir la app desde «Compartir», y se perderían los archivos camino de la página.
const SHARED = "conversor-compartido";
const SHARE = /^\/(es|en)\/compartir\/?$/;
const CONVERTER = { es: "/es/convertir-archivo", en: "/en/file-converter" };

async function save(request, response) {
  const cache = await caches.open(CACHE);
  await cache.put(request, response);
  const keys = await cache.keys();
  if (keys.length <= MAX_ENTRIES) return;
  const old = keys.filter((k) => !/^\/(codecs|fonts|opencv)\//.test(new URL(k.url).pathname));
  await Promise.all(old.slice(0, keys.length - MAX_ENTRIES).map((k) => cache.delete(k)));
}

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== SHARED).map((k) => caches.delete(k)))).then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  const shared = event.request.method === "POST" && url.origin === self.location.origin && SHARE.exec(url.pathname);
  if (shared) {
    event.respondWith(receiveShare(event.request, shared[1]));
    return;
  }
  if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  const immutable = url.pathname.startsWith("/_next/static/") || url.pathname.startsWith("/codecs/") || url.pathname.startsWith("/fonts/") ||
    url.pathname.startsWith("/opencv/");
  if (immutable) {
    // Recursos versionados: primero la caché.
    event.respondWith(
      caches.match(event.request).then((hit) => hit || fetch(event.request).then((res) => {
        // Un 404 o un 502 durante un despliegue no se guarda: se serviría para siempre.
        if (res.ok) {
          event.waitUntil(save(event.request, res.clone()).catch(() => undefined));
        }
        return res;
      })),
    );
    return;
  }
  if (event.request.mode === "navigate") {
    // Páginas: primero la red; sin conexión, la última copia.
    event.respondWith(
      fetch(event.request)
        .then((res) => {
          if (res.ok) {
            event.waitUntil(save(event.request, res.clone()).catch(() => undefined));
          }
          return res;
        })
        .catch(() =>
          caches.match(event.request)
            .then((hit) => hit || caches.match(event.request, { ignoreSearch: true }))
            .then((hit) => hit || offline(url))),
    );
  }
});

// «Compartir» con la app instalada (share_target del manifiesto): guarda los archivos y abre convertir-archivo, que los
// recoge con el número del envío. Sin archivos, o si algo falla, lo abre diciendo que no han llegado.
async function receiveShare(request, locale) {
  const target = new URL(CONVERTER[locale], self.location.origin);
  try {
    const files = (await request.formData()).getAll("files").filter((f) => typeof f !== "string");
    if (!files.length) throw new Error("sin archivos");
    const id = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
    const cache = await caches.open(SHARED);
    // Los de un envío anterior que ninguna página llegó a recoger.
    await Promise.all((await cache.keys()).map((k) => cache.delete(k)));
    await Promise.all(files.map((file, i) => cache.put(`/compartido/${id}/${i}`, new Response(file, {
      headers: { "Content-Type": file.type || "application/octet-stream", "X-Name": encodeURIComponent(file.name) },
    }))));
    target.searchParams.set("compartido", id);
  } catch {
    target.searchParams.set("compartido", "0");
  }
  return Response.redirect(target.href, 303);
}

// Sin conexión y sin copia de esa página: antes salía la portada en español (o el error del navegador si no estaba
// guardada). Ahora, una página propia en el idioma de la dirección con las páginas que sí se abren sin conexión (D-308).
const OFFLINE = {
  es: {
    title: "Sin conexión",
    text: "No hay conexión y esta página no está guardada en este navegador: solo se guardan las que ya has abierto. Se cargará sola cuando vuelva la conexión.",
    retry: "Volver a intentar",
    home: "Inicio",
    saved: "Páginas guardadas",
    savedText: "Se abren sin conexión. Las herramientas que trabajan en tu navegador funcionan también sin ella; las demás la necesitan para procesar el archivo.",
  },
  en: {
    title: "You're offline",
    text: "There is no connection and this page is not saved in this browser: only the pages you have already opened are. It will load by itself when the connection is back.",
    retry: "Try again",
    home: "Home",
    saved: "Saved pages",
    savedText: "They open offline. Tools that work in your browser also work without a connection; the others need it to process the file.",
  },
};
const MAX_LISTED = 40;
const ENTITIES = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };

const codePoint = (n) => (n >= 0 && n <= 0x10ffff ? String.fromCodePoint(n) : "");
const unescapeHtml = (s) =>
  s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (all, e) =>
    e[0] === "#" ? codePoint(e[1] === "x" || e[1] === "X" ? parseInt(e.slice(2), 16) : Number(e.slice(1))) : (ENTITIES[e.toLowerCase()] ?? all));
const escapeHtml = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

function localeOf(url) {
  const first = url.pathname.split("/")[1];
  if (first === "es" || first === "en") return first;
  // La raíz elige idioma por el navegador, con el español por defecto, como hace la web.
  return (self.navigator.language || "").toLowerCase().startsWith("en") ? "en" : "es";
}

/** Las páginas guardadas en ese idioma por orden alfabético de su título, sin el nombre de la web; la portada, la primera. */
async function savedPages(locale, current) {
  const cache = await caches.open(CACHE);
  const keys = (await cache.keys()).reverse();
  const pages = new Map();
  for (const key of keys) {
    if (pages.size >= MAX_LISTED) break;
    const url = new URL(key.url);
    if (url.pathname.split("/")[1] !== locale || url.pathname === current || pages.has(url.pathname)) continue;
    const res = await cache.match(key);
    if (!res || !(res.headers.get("content-type") || "").includes("text/html")) continue;
    const found = /<title[^>]*>([\s\S]*?)<\/title>/i.exec(await res.text());
    const title = found && unescapeHtml(found[1].replace(/<[^>]*>/g, "")).replace(/\s+\|[^|]*$/, "").trim();
    if (title) pages.set(url.pathname, title);
  }
  const home = `/${locale}`;
  return [...pages]
    .map(([href, title]) => ({ href, title: href === home ? OFFLINE[locale].home : title }))
    .sort((a, b) => (a.href === home ? -1 : b.href === home ? 1 : a.title.localeCompare(b.title, locale)));
}

// Se carga sola cuando el servidor vuelve a contestar. No basta con recargar una vez en el «online»: llega antes de que la red
// funcione de verdad, y si lo caído es el servidor no llega nunca. Se pregunta cada 2 s, el doble cada vez y como mucho cada
// 30 s, y siempre se espera antes de la primera pregunta para no recargar sin parar (D-361). Chromium lanza también un «online» falso (con `navigator.onLine` aún en false) en la
// página que se abandona al empezar una navegación: sin comprobarlo, la recarga cortaba el clic en una página guardada.
const RETRY = `let leaving = false, wait = 2000, timer;
addEventListener("beforeunload", () => { leaving = true; });
async function retry() {
  clearTimeout(timer);
  const up = navigator.onLine && await fetch("/api/health", { cache: "no-store" }).then((r) => r.ok, () => false);
  if (leaving) return;
  if (up) return location.reload();
  clearTimeout(timer);
  timer = setTimeout(retry, wait);
  wait = Math.min(wait * 2, 30000);
}
addEventListener("online", () => { if (navigator.onLine && !leaving) { wait = 2000; retry(); } });
timer = setTimeout(retry, wait);`;

async function offline(url) {
  const locale = localeOf(url);
  const t = OFFLINE[locale];
  const pages = await savedPages(locale, url.pathname).catch(() => []);
  const list = pages.length
    ? `<h2>${t.saved}</h2><p>${t.savedText}</p><ul>${pages.map((p) => `<li><a href="${escapeHtml(p.href)}">${escapeHtml(p.title)}</a></li>`).join("")}</ul>`
    : "";
  const html = `<!doctype html><html lang="${locale}" style="color-scheme:light dark"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>${t.title}</title>
<style>body{margin:0;font-family:system-ui,sans-serif;line-height:1.6}main{max-width:36rem;margin:0 auto;padding:4rem 1rem}
h1{font-size:1.75rem;line-height:1.25}h2{font-size:1.15rem;margin-top:2.5rem}a{color:inherit}ul{padding-left:1.25rem}
.retry{display:inline-block;padding:.6rem 1.1rem;border:1px solid currentColor;border-radius:.5rem;text-decoration:none}</style></head>
<body><main><h1>${t.title}</h1><p>${t.text}</p><p><a class="retry" href="${escapeHtml(url.pathname + url.search)}">${t.retry}</a></p>${list}</main>
<script>${RETRY}</script></body></html>`;
  return new Response(html, { status: 503, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
}
