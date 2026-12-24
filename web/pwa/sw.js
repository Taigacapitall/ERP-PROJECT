/* global self, caches */
// Service worker de la COQUE seulement (ADR-037) : aucune réponse de l'API n'est jamais mise en cache.
const PREFIX = "vorpal-shell-";
const CACHE = PREFIX + "__VERSION__";
// eslint-disable-next-line no-undef -- remplacé au build par pwa/vite-plugin.ts
const FILES = __FILES__;
const SERVER = /^\/(api|healthz|readyz)(\/|$)/;

self.addEventListener("install", (event) => {
  const requests = FILES.map((url) => new Request(url, { cache: "reload" }));
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(requests)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k.startsWith(PREFIX) && k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

// La nouvelle version n'est activée que sur demande de l'utilisateur.
self.addEventListener("message", (event) => {
  if (event.data === "skip-waiting") void self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin || SERVER.test(url.pathname)) return;
  const navigation = request.mode === "navigate";
  if (!navigation && !FILES.includes(url.pathname)) return;
  const key = navigation ? "/index.html" : url.pathname;
  event.respondWith(
    caches
      .open(CACHE)
      .then((cache) => cache.match(key, { ignoreVary: true }))
      .then((cached) => cached ?? fetch(request)),
  );
});
