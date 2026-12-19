// Service worker: lets the app install and keep working offline after the first visit.
// Change the version numbers below whenever you update the site, so visitors get the new files.
const APP = "psa-app-v3", ENGINE = "psa-engine-v1";
const SHELL = ["./", "index.html", "sample_sales.csv", "manifest.webmanifest", "static/style.css", "static/app.js", "static/worker.js",
  "static/icon.png", "static/icon-192.png", "static/icon-512.png", "static/hero.jpg", "static/background.jpg",
  "static/python/analyzer.py", "static/python/insights.py", "static/python/api.py"];

self.addEventListener("install", e => e.waitUntil(caches.open(APP).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(
  caches.keys().then(keys => Promise.all(keys.filter(k => k !== APP && k !== ENGINE).map(k => caches.delete(k)))).then(() => self.clients.claim())));

self.addEventListener("fetch", e => {
  if (e.request.method !== "GET") return;
  const url = new URL(e.request.url);
  if (url.origin === location.origin) {
    // The app's own files: show the saved copy at once, and refresh it in the background.
    e.respondWith(caches.open(APP).then(async cache => {
      const saved = await cache.match(e.request, {ignoreSearch: true});
      const fresh = fetch(e.request).then(r => { if (r.ok) cache.put(e.request, r.clone()); return r; }).catch(() => saved);
      return saved || fresh;
    }));
  } else if (url.hostname === "cdn.jsdelivr.net" && url.pathname.startsWith("/pyodide/")) {
    // The analysis engine (Pyodide and pandas): download once, then it works offline.
    e.respondWith(caches.open(ENGINE).then(async cache => {
      const saved = await cache.match(e.request);
      if (saved) return saved;
      const r = await fetch(e.request);
      if (r.ok || r.type === "opaque") cache.put(e.request, r.clone());
      return r;
    }));
  }
});
