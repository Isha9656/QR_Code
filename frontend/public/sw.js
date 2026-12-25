const CACHE_PREFIX = 'qr-manager-';
const CACHE_NAME = 'qr-manager-v4';
const STATIC_ASSETS = [
  '/qr/',
  '/qr/index.html',
];
const STATIC_FILE_ALLOWLIST = new Set([
  '/qr/register-sw.js',
  '/qr/manifest.json',
  '/qr/favicon.svg',
  '/qr/vajra-icon.png',
  '/qr/icon-192.png',
  '/qr/icon-512.png',
  '/qr/icons.svg',
]);

function isCacheableResponse(response) {
  if (!response || !response.ok || response.type !== 'basic') {
    return false;
  }
  const cacheControl = (response.headers && response.headers.get('Cache-Control')) || '';
  const directives = cacheControl.toLowerCase();
  if (directives.includes('no-store') || directives.includes('private')) {
    return false;
  }
  if (response.headers && response.headers.has('Set-Cookie')) {
    return false;
  }
  return true;
}

function isAllowlistedStaticAsset(pathname) {
  return pathname.startsWith('/qr/assets/') || STATIC_FILE_ALLOWLIST.has(pathname);
}

// Install - cache essential shell assets
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(STATIC_ASSETS))
  );
  self.skipWaiting();
});

// Activate - evict only obsolete QR-specific caches (preserve other VAJRA app caches)
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME)
          .map((key) => caches.delete(key))
      )
    )
  );
  self.clients.claim();
});

// Fetch - strictly scoped to same-origin /qr/ static assets and navigation
self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') {
    return;
  }

  // Never intercept Authorization-bearing requests
  if (request.headers && request.headers.has('Authorization')) {
    return;
  }

  const url = new URL(request.url);

  // Never intercept cross-origin requests (e.g. external CDNs)
  if (url.origin !== self.location.origin) {
    return;
  }

  // Never intercept API calls, QR redirects, or sw.js itself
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

  // Network first for HTML / navigation so updated SPA bundles are picked up immediately
  if (request.mode === 'navigate' || url.pathname === '/qr/' || url.pathname === '/qr/index.html') {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (isCacheableResponse(response)) {
            const responseClone = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, responseClone));
          }
          return response;
        })
        .catch(() => caches.match('/qr/') || caches.match('/qr/index.html'))
    );
    return;
  }

  // Cache first only for explicitly allowlisted static assets under /qr/
  if (!isAllowlistedStaticAsset(url.pathname)) {
    return;
  }

  event.respondWith(
    caches.match(request).then((cached) => {
      return (
        cached ||
        fetch(request)
          .then((response) => {
            if (isCacheableResponse(response)) {
              const responseClone = response.clone();
              caches.open(CACHE_NAME).then((cache) => cache.put(request, responseClone));
            }
            return response;
          })
          .catch(() => new Response('Offline', { status: 503 }))
      );
    })
  );
});
