// Service worker (8.3): las herramientas de navegador siguen funcionando sin conexión una vez usadas.
const CACHE = "conversor-v5";
// El WebAssembly (/codecs/, con el resumen del contenido en el nombre) y las fuentes se guardan la primera vez que se usan: la
// Noto que iba aquí eran 316 KB en la primera visita a cualquier página (D-287).
const PRECACHE = ["/icon.svg"];
// Cada despliegue deja sus archivos de /_next/static: se quitan los más antiguos, pero no los códecs ni las fuentes.
const MAX_ENTRIES = 400;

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
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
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
        .catch(() => caches.match(event.request).then((hit) => hit || caches.match("/es"))),
    );
  }
});
