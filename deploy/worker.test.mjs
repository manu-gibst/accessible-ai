import assert from 'node:assert/strict';
import { test, mock } from 'node:test';
import worker from './worker.mjs';

test('static page stays available without a desktop connector', async () => {
  const env = { ASSETS: { fetch: async () => new Response('<html>Upload</html>') } };
  const response = await worker.fetch(new Request('https://manu.wiphk.com/'), env);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Referrer-Policy'), 'no-referrer');
  assert.match(response.headers.get('Content-Security-Policy'), /img-src 'self' blob: data:/);
  assert.match(await response.text(), /Upload/);
});

test('share page forwards only its private path without app credentials', async () => {
  const token = 'a'.repeat(43);
  const upstream = mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(String(url), `https://manu-relay.wiphk.com/share/${token}`);
    assert.equal(options.headers?.Cookie, undefined);
    return new Response('<html>Shared answer</html>', { headers: { 'Content-Type': 'text/html' } });
  });
  try {
    const response = await worker.fetch(new Request(`https://manu.wiphk.com/share/${token}?token=secret`, {
      headers: { Cookie: 'private=1', Authorization: 'Bearer secret' },
    }), { DESKTOP_ORIGIN: 'https://manu-relay.wiphk.com' });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get('Cache-Control'), 'no-store');
    assert.equal(response.headers.get('Referrer-Policy'), 'no-referrer');
    assert.match(response.headers.get('Content-Security-Policy'), /script-src 'self'/);
    assert.match(await response.text(), /Shared answer/);
    assert.equal((await worker.fetch(new Request('https://manu.wiphk.com/share/invalid'), {})).status, 404);
  } finally { upstream.mock.restore(); }
});

test('websocket route rejects ordinary HTTP', async () => {
  const response = await worker.fetch(new Request('https://manu.wiphk.com/ws'), {});
  assert.equal(response.status, 426);
});

test('websocket route refuses unconfigured or arbitrary upstreams', async () => {
  for (const origin of [undefined, 'http://127.0.0.1', 'https://example.com', 'https://valid.trycloudflare.com.evil.com', 'http://manu-relay.wiphk.com', 'https://manu-relay.wiphk.com.evil.com']) {
    const response = await worker.fetch(new Request('https://manu.wiphk.com/ws', { headers: { Upgrade: 'websocket' } }), { DESKTOP_ORIGIN: origin });
    assert.equal(response.status, 503);
  }
});

test('websocket route accepts the fixed Contabo relay origin', async () => {
  const upgrade = { status: 101, webSocket: {} };
  const upstream = mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(String(url), 'https://manu-relay.wiphk.com/ws?token=test-token');
    assert.equal(options.headers.get('Host'), 'manu-relay.wiphk.com');
    return upgrade;
  });
  try {
    const response = await worker.fetch(new Request('https://manu.wiphk.com/ws?token=test-token', { headers: { Upgrade: 'websocket' } }), { DESKTOP_ORIGIN: 'https://manu-relay.wiphk.com' });
    assert.equal(response, upgrade);
  } finally {
    upstream.mock.restore();
  }
});

test('websocket route forwards the cookie and the Origin to the app', async () => {
  const upgrade = { status: 101, webSocket: {} };
  const upstream = mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(String(url), 'https://desktop-test.trycloudflare.com/ws?token=test-token');
    assert.equal(options.headers.get('Upgrade'), 'websocket');
    assert.equal(options.headers.get('Cookie'), 'aai_device=abc');
    assert.equal(options.headers.get('Origin'), 'https://manu.wiphk.com');
    assert.equal(options.headers.get('Host'), 'desktop-test.trycloudflare.com');
    return upgrade;
  });
  try {
    const response = await worker.fetch(new Request('https://manu.wiphk.com/ws?token=test-token', { headers: { Upgrade: 'websocket', Cookie: 'aai_device=abc', Origin: 'https://manu.wiphk.com' } }), { DESKTOP_ORIGIN: 'https://desktop-test.trycloudflare.com' });
    assert.equal(response, upgrade);
    assert.equal(upstream.mock.calls.length, 1);
  } finally {
    upstream.mock.restore();
  }
});

test('the app Set-Cookie on the 101 reaches the browser untouched', async () => {
  const upgrade = { status: 101, webSocket: {}, headers: new Headers({ 'Set-Cookie': 'aai_device=new; HttpOnly; Secure' }) };
  const upstream = mock.method(globalThis, 'fetch', async () => upgrade);
  try {
    const response = await worker.fetch(new Request('https://manu.wiphk.com/ws', { headers: { Upgrade: 'websocket' } }), { DESKTOP_ORIGIN: 'https://manu-relay.wiphk.com' });
    assert.equal(response, upgrade);
    assert.equal(response.headers.get('Set-Cookie'), 'aai_device=new; HttpOnly; Secure');
  } finally { upstream.mock.restore(); }
});

test('join, pairing and admin routes serve their static pages with security headers', async () => {
  const requested = [];
  const env = { ASSETS: { fetch: async request => {
    const path = new URL(request.url).pathname;
    requested.push(path);
    return new Response(`page:${path}`, { headers: { 'Content-Type': 'text/html' } });
  } } };
  const cases = [['/join/abc', '/join'], ['/pair/abc', '/join'], ['/admin', '/admin']];
  for (const [path, asset] of cases) {
    const response = await worker.fetch(new Request(`https://manu.wiphk.com${path}`), env);
    assert.equal(response.status, 200);
    assert.equal(await response.text(), `page:${asset}`);
    assert.equal(response.headers.get('Cache-Control'), 'no-store');
    const admin = path === '/admin';
    assert.equal(response.headers.get('Referrer-Policy'), admin ? 'strict-origin' : 'no-referrer');
    assert.equal(response.headers.get('X-Content-Type-Options'), 'nosniff');
    const csp = response.headers.get('Content-Security-Policy');
    assert.match(csp, /frame-ancestors 'none'/);
    // Only /admin may load Google sign-in.
    assert.equal(csp.includes('https://accounts.google.com/gsi/client'), admin);
  }
  assert.deepEqual(requested, ['/join', '/join', '/admin']);
});

test('cloud fallback requires its secrets and the shared access token', async () => {
  const calls = [];
  const env = {
    DESKTOP_ORIGIN: 'https://manu-relay.wiphk.com',
    OPENAI_API_KEY: 'fake-test-key', ACCESSIBLE_AI_TOKEN: 'correct-token',
    FALLBACK: { getByName: name => {
      assert.equal(name, 'personal');
      return { fetch: async request => { calls.push(request.url); return new Response('cloud', {status: 200}); } };
    } },
  };
  const makeRequest = token => new Request(`https://manu.wiphk.com/ws?backend=cloud&token=${token}`, {headers: {Upgrade: 'websocket'}});
  assert.equal((await worker.fetch(makeRequest('wrong'), env)).status, 401);
  assert.equal(calls.length, 0);
  assert.equal((await worker.fetch(makeRequest('correct-token'), env)).status, 200);
  assert.equal(calls.length, 1);
  assert.doesNotMatch(calls[0], /token=/);
  assert.equal((await worker.fetch(makeRequest('correct-token'), {...env, OPENAI_API_KEY: undefined})).status, 503);
});

test('offline desktop routes to cloud fallback', async () => {
  const upstream = mock.method(globalThis, 'fetch', async () => new Response('offline', {status: 503}));
  try {
    const env = {
      DESKTOP_ORIGIN: 'https://manu-relay.wiphk.com',
      OPENAI_API_KEY: 'fake-test-key', ACCESSIBLE_AI_TOKEN: 'correct-token',
      FALLBACK: {getByName: () => ({fetch: async () => new Response('cloud', {status: 200})})},
    };
    const request = new Request('https://manu.wiphk.com/ws?token=correct-token', {headers: {Upgrade: 'websocket'}});
    assert.equal((await worker.fetch(request, env)).status, 200);
  } finally { upstream.mock.restore(); }
});

test('desktop-only settings socket never falls back to the cloud', async () => {
  const upstream = mock.method(globalThis, 'fetch', async () => new Response('offline', {status: 503}));
  let fallbackCalls = 0;
  try {
    const env = {
      DESKTOP_ORIGIN: 'https://manu-relay.wiphk.com',
      OPENAI_API_KEY: 'fake-test-key', ACCESSIBLE_AI_TOKEN: 'correct-token',
      FALLBACK: {getByName: () => { fallbackCalls++; return {fetch: async () => new Response('cloud')}; }},
    };
    const request = new Request('https://manu.wiphk.com/ws?backend=desktop&preview=1&token=correct-token', {headers: {Upgrade: 'websocket'}});
    assert.equal((await worker.fetch(request, env)).status, 503);
    assert.equal(fallbackCalls, 0);
  } finally { upstream.mock.restore(); }
});
