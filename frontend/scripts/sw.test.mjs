import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const swSource = fs.readFileSync(
  path.resolve(import.meta.dirname, '../public/sw.js'),
  'utf8'
);

function createSwHarness({ initialCaches = {}, fetchImpl } = {}) {
  const listeners = new Map();
  const cacheStore = new Map(
    Object.entries(initialCaches).map(([k, v]) => [k, new Map(Object.entries(v))])
  );

  const cachesMock = {
    async open(name) {
      if (!cacheStore.has(name)) cacheStore.set(name, new Map());
      const bucket = cacheStore.get(name);
      return {
        async addAll(urls) {
          for (const u of urls) bucket.set(u, { url: u, status: 200 });
        },
        async put(req, res) {
          const key = typeof req === 'string' ? req : req.url;
          bucket.set(key, res);
        },
      };
    },
    async keys() {
      return [...cacheStore.keys()];
    },
    async delete(name) {
      return cacheStore.delete(name);
    },
    async match(req) {
      const key = typeof req === 'string' ? req : req.url;
      for (const bucket of cacheStore.values()) {
        if (bucket.has(key)) return bucket.get(key);
      }
      return undefined;
    },
  };

  const selfMock = {
    location: { origin: 'https://vajra-tech.in' },
    addEventListener(type, fn) {
      listeners.set(type, fn);
    },
    skipWaiting() {},
    clients: { claim() {} },
  };

  const context = vm.createContext({
    self: selfMock,
    caches: cachesMock,
    fetch: fetchImpl || (async () => { throw new Error('unexpected fetch'); }),
    URL,
    Response,
  });

  vm.runInContext(swSource, context);

  return {
    cacheStore,
    async dispatchActivate() {
      let p;
      listeners.get('activate')({ waitUntil(promise) { p = promise; } });
      await p;
    },
    async dispatchFetch(request) {
      let respondedWith = null;
      listeners.get('fetch')({
        request,
        respondWith(promise) { respondedWith = promise; },
      });
      return respondedWith ? await respondedWith : null;
    },
  };
}

function makeRequest(url, { method = 'GET', headers = {}, mode = 'cors' } = {}) {
  return {
    url,
    method,
    mode,
    headers: new Headers(headers),
  };
}

function makeResponse(body, { status = 200, type = 'basic', headers = {} } = {}) {
  const h = new Headers(headers);
  return {
    ok: status >= 200 && status < 300,
    status,
    type,
    headers: h,
    body,
    clone() {
      return makeResponse(body, { status, type, headers });
    },
  };
}

test('activate evicts only obsolete qr-manager-* caches and preserves other app caches', async () => {
  const harness = createSwHarness({
    initialCaches: {
      'qr-manager-v3': { '/qr/': {} },
      'qr-manager-v4': { '/qr/': {} },
      'vajra-other-app-v1': { '/': {} },
    },
  });
  await harness.dispatchActivate();
  assert.equal(harness.cacheStore.has('qr-manager-v3'), false);
  assert.equal(harness.cacheStore.has('qr-manager-v4'), true);
  assert.equal(harness.cacheStore.has('vajra-other-app-v1'), true);
});

test('fetch ignores cross-origin, non-GET, API, non-/qr/, sw.js, and Authorization requests', async () => {
  let fetchCalled = 0;
  const harness = createSwHarness({
    fetchImpl: async () => {
      fetchCalled += 1;
      return makeResponse('ok');
    },
  });

  const ignored = [
    makeRequest('https://fonts.gstatic.com/s/inter/v1/font.woff2'),
    makeRequest('https://vajra-tech.in/qr/assets/app.js', { method: 'POST' }),
    makeRequest('https://vajra-tech.in/qr-api/api/qr'),
    makeRequest('https://vajra-tech.in/api/auth/me'),
    makeRequest('https://vajra-tech.in/q/abc123'),
    makeRequest('https://vajra-tech.in/qr/sw.js'),
    makeRequest('https://vajra-tech.in/admin'),
    makeRequest('https://vajra-tech.in/b/nartaghar/review'),
    makeRequest('https://vajra-tech.in/qr/assets/app.js', {
      headers: { Authorization: 'Bearer secret-token' },
    }),
  ];

  for (const req of ignored) {
    const res = await harness.dispatchFetch(req);
    assert.equal(res, null, `expected null for ${req.url}`);
  }
  assert.equal(fetchCalled, 0);
});

test('fetch respects Cache-Control: no-store and private directives', async () => {
  const harness = createSwHarness({
    fetchImpl: async (req) => {
      if (req.url.includes('nostore')) {
        return makeResponse('secret', { headers: { 'Cache-Control': 'no-store' } });
      }
      return makeResponse('private-data', { headers: { 'Cache-Control': 'private, max-age=60' } });
    },
  });

  await harness.dispatchFetch(makeRequest('https://vajra-tech.in/qr/assets/nostore.js'));
  await harness.dispatchFetch(makeRequest('https://vajra-tech.in/qr/assets/private.js'));

  const v4 = harness.cacheStore.get('qr-manager-v4');
  assert.equal(v4, undefined);
});

test('fetch caches allowlisted basic static assets and /qr/ navigation when cacheable', async () => {
  const harness = createSwHarness({
    fetchImpl: async (req) => makeResponse(`ok:${req.url}`, { headers: { 'Cache-Control': 'public, max-age=3600' } }),
  });

  await harness.dispatchFetch(makeRequest('https://vajra-tech.in/qr/assets/index-abc.js'));
  await harness.dispatchFetch(makeRequest('https://vajra-tech.in/qr/', { mode: 'navigate' }));
  // Non-allowlisted path under /qr/ must not be intercepted/cached
  const nonStatic = await harness.dispatchFetch(makeRequest('https://vajra-tech.in/qr/some-unknown-data.json'));
  assert.equal(nonStatic, null);

  const v4 = harness.cacheStore.get('qr-manager-v4');
  assert.equal(v4.has('https://vajra-tech.in/qr/assets/index-abc.js'), true);
  assert.equal(v4.has('https://vajra-tech.in/qr/'), true);
  assert.equal(v4.has('https://vajra-tech.in/qr/some-unknown-data.json'), false);
});
