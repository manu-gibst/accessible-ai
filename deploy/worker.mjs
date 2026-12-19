const PAGE_CSP = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'";
const ADMIN_CSP = "default-src 'self'; script-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/client; style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style; frame-src https://accounts.google.com/gsi/; connect-src 'self' https://accounts.google.com/gsi/; img-src 'self' data: https://*.googleusercontent.com; base-uri 'none'; frame-ancestors 'none'";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname.startsWith('/share/')) {
      if (request.method !== 'GET' || !/^\/share\/[A-Za-z0-9_-]{43}(?:\/image)?$/.test(url.pathname))
        return new Response('Not found.', { status: 404 });
      const origin = env.DESKTOP_ORIGIN || '';
      if (origin !== 'https://manu-relay.wiphk.com' &&
          !/^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/.test(origin))
        return new Response('Desktop connector is offline.', { status: 503 });
      const upstream = new URL(url.pathname, origin);
      try {
        const response = await fetch(upstream, {
          method: 'GET', headers: { Accept: request.headers.get('Accept') || '*/*' },
          redirect: 'manual', signal: AbortSignal.timeout(10000),
        });
        const headers = new Headers(response.headers);
        headers.set('Cache-Control', 'no-store');
        headers.set('Referrer-Policy', 'no-referrer');
        headers.set('X-Content-Type-Options', 'nosniff');
        headers.set('X-Robots-Tag', 'noindex, nofollow');
        headers.set('Content-Security-Policy', "default-src 'none'; img-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'");
        return new Response(response.body, { status: response.status, headers });
      } catch {
        return new Response('Desktop connector is offline.', { status: 503 });
      }
    }
    if (url.pathname === '/ws') {
      if (request.method !== 'GET' || request.headers.get('Upgrade')?.toLowerCase() !== 'websocket') {
        return new Response('WebSocket upgrade required.', { status: 426 });
      }
      const fallback = async () => {
        if (!env.FALLBACK || !env.OPENAI_API_KEY || !env.ACCESSIBLE_AI_TOKEN)
          return new Response('Desktop connector is offline; cloud fallback is not configured.', { status: 503 });
        const supplied = url.searchParams.get('token') || '';
        const expected = env.ACCESSIBLE_AI_TOKEN;
        const hash = async value => new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value)));
        const [a, b] = await Promise.all([hash(supplied), hash(expected)]);
        let mismatch = Number(supplied.length !== expected.length);
        for (let i = 0; i < a.length; i++) mismatch |= a[i] ^ b[i];
        if (mismatch) return new Response('Unauthorized.', { status: 401 });
        const internalUrl = new URL(request.url);
        internalUrl.searchParams.delete('token');
        return env.FALLBACK.getByName('personal').fetch(new Request(internalUrl, request));
      };
      if (url.searchParams.get('backend') === 'cloud') return fallback();
      const desktopOnly = url.searchParams.get('backend') === 'desktop';
      const offline = () => new Response('Desktop connector is offline.', { status: 503 });
      const origin = env.DESKTOP_ORIGIN || '';
      if (origin !== 'https://manu-relay.wiphk.com' &&
          !/^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/.test(origin)) {
        return desktopOnly ? offline() : fallback();
      }
      const upstream = new URL(request.url);
      upstream.protocol = 'https:';
      upstream.host = new URL(env.DESKTOP_ORIGIN).host;
      upstream.pathname = '/ws';
      const headers = new Headers(request.headers);
      headers.set('Host', upstream.host);
      try {
        const response = await fetch(upstream, { method: 'GET', headers, redirect: 'manual', signal: AbortSignal.timeout(5000) });
        if ([502, 503, 504].includes(response.status)) return desktopOnly ? offline() : fallback();
        return response;
      } catch {
        return desktopOnly ? offline() : fallback();
      }
    }
    let assetRequest = request;
    if (/^\/(?:join|pair)\/[^/]+$/.test(url.pathname)) assetRequest = new Request(new URL('/join', request.url), request);
    else if (url.pathname === '/admin') assetRequest = new Request(new URL('/admin', request.url), request);
    const response = await env.ASSETS.fetch(assetRequest);
    const admin = url.pathname === '/admin';
    const headers = new Headers(response.headers);
    headers.set('Cache-Control', 'no-store');
    // Google sign-in on /admin needs the page origin as referrer, and its own frames.
    headers.set('Referrer-Policy', admin ? 'strict-origin' : 'no-referrer');
    headers.set('X-Content-Type-Options', 'nosniff');
    headers.set('Content-Security-Policy', admin ? ADMIN_CSP : PAGE_CSP);
    return new Response(response.body, { status: response.status, headers });
  },
};
