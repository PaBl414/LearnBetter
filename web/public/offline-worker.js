/* Only the app shell and static assets are cached here. Study data lives in IndexedDB. */
const shell = "lernbetter-shell-20";
const offline = "/offline";
const setup = "/offline-assets";
const fixed = [offline, "/offline.webmanifest", "/offline-icon-192.png", "/offline-icon-512.png"];

async function prepare() {
  const response = await fetch(setup, { cache: "reload" });
  if (!response.ok) throw Error("Static manifest unavailable");
  const assets = (await response.json()).filter(path => /^\/ui-assets\/[\w.-]+$/.test(path));
  const cache = await caches.open(shell);
  await cache.addAll([...fixed, ...assets].map(path => new Request(path, { cache: "reload" })));
}

self.addEventListener("install", event => event.waitUntil(prepare().then(() => self.skipWaiting())));
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("message", event => {
  if (event.data === "prepare") event.waitUntil(prepare().then(
    () => event.ports[0]?.postMessage(true), () => event.ports[0]?.postMessage(false)));
});
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin ||
      (!fixed.includes(url.pathname) && !/^\/ui-assets\/[\w.-]+$/.test(url.pathname))) return;
  const cached = async () => (await caches.open(shell)).match(url.pathname);
  if (event.request.mode === "navigate") {
    event.respondWith(fetch(event.request).catch(async () => await cached() || Response.error()));
  } else {
    event.respondWith(cached().then(found => found || fetch(event.request)));
  }
});
