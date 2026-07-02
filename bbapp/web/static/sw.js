/* VitalForge service worker.
 *
 * Caching contract (deliberately conservative — a PWA that serves stale UI or
 * stale data is worse than no PWA):
 *   - navigations  : network-first, cached shell only as an OFFLINE fallback,
 *                    so a deploy always reaches users on next open.
 *   - /api/*       : never intercepted. Data is always live.
 *   - same-origin static (manifest, icons): stale-while-revalidate.
 *   - fonts + exercise diagrams (cross-origin): stale-while-revalidate.
 *
 * Bump VERSION whenever static assets change shape; old caches are deleted on
 * activate.
 */

const VERSION = 'v1';
const CACHE = 'vitalforge-' + VERSION;
const PRECACHE = [
  '/',
  '/static/manifest.json',
  '/static/icons/icon-192.png',
  '/static/icons/icon-512.png',
  '/static/icons/icon-maskable-512.png',
];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

async function networkFirst(req) {
  const cache = await caches.open(CACHE);
  try {
    const res = await fetch(req);
    if (res.ok) cache.put('/', res.clone());   // keep the offline shell fresh
    return res;
  } catch (err) {
    return (await cache.match('/')) || Response.error();
  }
}

async function staleWhileRevalidate(req) {
  const cache = await caches.open(CACHE);
  const cached = await cache.match(req);
  const refresh = fetch(req)
    .then((res) => {
      if (res.ok || res.type === 'opaque') cache.put(req, res.clone());
      return res;
    })
    .catch(() => cached);
  return cached || refresh;
}

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.pathname.startsWith('/api/')) return; // live data, always
  if (e.request.mode === 'navigate') { e.respondWith(networkFirst(e.request)); return; }
  const cacheable =
    url.origin === location.origin ||
    url.hostname === 'fonts.googleapis.com' ||
    url.hostname === 'fonts.gstatic.com' ||
    url.hostname === 'raw.githubusercontent.com';   // exercise diagrams
  if (cacheable) e.respondWith(staleWhileRevalidate(e.request));
});
