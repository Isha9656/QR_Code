const CACHE_NAME = 'qr-manager-v4';
const STATIC_ASSETS = [
  '/qr/',
  '/qr/index.html',
];

// Install - cache essential assets
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(STATIC_ASSETS);
    })
  );
  self.skipWaiting();
});

// Activate - clean old caches (including qr-manager-v3)
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))
      );
    })
  );
  self.clients.claim();
});

// Fetch - strictly scoped to same-origin /qr/ static assets and navigation
self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') {
    return;
  }

  const url = new URL(event.request.url);

  // Never intercept cross-origin requests (e.g. external CDNs)
  if (url.origin !== self.location.origin) {
    return;
  }

  // Never cache or intercept API calls, QR redirects, or sw.js itself
  if (
    url.pathname.startsWith('/qr-api/') ||
    url.pathname.startsWith('/api/') ||
    url.pathname.startsWith('/q/') ||
    url.pathname === '/qr/sw.js'
  ) {
    return;
  }

  // Do not interfere with other VAJRA applications outside /qr/
  if (!url.pathname.startsWith('/qr/')) {
    return;
  }

  // Network first for HTML / navigation so updated SPA bundles are always picked up immediately
  if (event.request.mode === 'navigate' || url.pathname === '/qr/' || url.pathname.endsWith('.html')) {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          if (response.ok && response.type === 'basic') {
            const responseClone = response.clone();
            caches.open(CACHE_NAME).then((cache) => {
              cache.put(event.request, responseClone);
            });
          }
          return response;
        })
        .catch(() => caches.match('/qr/') || caches.match('/qr/index.html'))
    );
    return;
  }

  // Cache first for same-origin static assets under /qr/, fallback to network
  event.respondWith(
    caches.match(event.request).then((cached) => {
      return cached || fetch(event.request).then((response) => {
        if (response.ok && response.type === 'basic') {
          const responseClone = response.clone();
          caches.open(CACHE_NAME).then((cache) => {
            cache.put(event.request, responseClone);
          });
        }
        return response;
      }).catch(() => {
        return new Response('Offline', { status: 503 });
      });
    })
  );
});
