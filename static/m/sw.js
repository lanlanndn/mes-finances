/* Service worker : l'appli s'ouvre sans réseau, et la file part en arrière-plan quand c'est possible. */
importScripts("/m/idb.js");
const CACHE = "finances-mobile-v3";
const COQUILLE = ["/m/", "/m/app.js", "/m/idb.js", "/m/style.css", "/m/manifest.webmanifest",
  "/m/icone-180.png", "/m/icone-192.png", "/m/icone-512.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(COQUILLE)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

// coquille : réseau d'abord (pour les mises à jour), cache si le PC ne répond pas vite
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin || u.pathname.startsWith("/api/")) return;
  const cle = u.pathname === "/m" || u.pathname === "/m/index.html" ? "/m/" : u.pathname;
  e.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const reseau = fetch(e.request).then((r) => {
      if (r.ok) cache.put(cle, r.clone());
      return r;
    });
    const enCache = await cache.match(cle);
    if (!enCache) return reseau;
    const delai = new Promise((ok) => setTimeout(() => ok(enCache), 2500));
    return Promise.race([reseau.catch(() => enCache), delai]);
  })());
});

// Android (Chrome) : envoi de la file en arrière-plan dès que le réseau revient
self.addEventListener("sync", (e) => {
  if (e.tag === "envoyer-depenses") {
    e.waitUntil(synchroniser().then((r) => { if (!r.ok && r.raison === "injoignable") throw new Error("PC injoignable"); }));
  }
});
self.addEventListener("periodicsync", (e) => {
  if (e.tag === "envoyer-depenses") e.waitUntil(synchroniser());
});
