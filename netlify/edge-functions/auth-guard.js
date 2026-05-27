const COOKIE_NAME = 'landscape_auth';

function parseCookies(header) {
  return Object.fromEntries(
    String(header || '')
      .split(';')
      .map((part) => part.trim())
      .filter(Boolean)
      .map((part) => {
        const index = part.indexOf('=');
        if (index < 0) return [part, ''];
        return [part.slice(0, index), decodeURIComponent(part.slice(index + 1))];
      })
  );
}

function normalizePhone(value) {
  return String(value || '').replace(/\D/g, '');
}

function whitelist() {
  return new Set(
    String(Netlify.env.get('AUTH_PHONE_WHITELIST') || '')
      .split(/[\s,，;；|]+/)
      .map(normalizePhone)
      .filter(Boolean)
  );
}

function base64UrlToText(value) {
  const normalized = value.replace(/-/g, '+').replace(/_/g, '/');
  const padded = normalized + '='.repeat((4 - (normalized.length % 4)) % 4);
  return atob(padded);
}

function base64Url(bytes) {
  let binary = '';
  bytes.forEach((byte) => {
    binary += String.fromCharCode(byte);
  });
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
}

async function sign(data, secret) {
  const key = await crypto.subtle.importKey(
    'raw',
    new TextEncoder().encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const signature = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(data));
  return base64Url(new Uint8Array(signature));
}

async function isValidToken(token) {
  const secret = Netlify.env.get('AUTH_SECRET') || Netlify.env.get('SAVE_SECRET');
  if (!secret || !token) return false;

  const parts = token.split('.');
  if (parts.length !== 3) return false;

  const [phonePart, expiresAt, signature] = parts;
  const payload = `${phonePart}.${expiresAt}`;
  const expected = await sign(payload, secret);
  if (signature !== expected) return false;

  const phone = normalizePhone(base64UrlToText(phonePart));
  if (!whitelist().has(phone)) return false;

  const expiry = Number(expiresAt);
  return Number.isFinite(expiry) && expiry > Math.floor(Date.now() / 1000);
}

export default async (request, context) => {
  const url = new URL(request.url);
  const path = url.pathname;
  const publicPaths = [
    '/login.html',
    '/favicon.ico',
    '/.netlify/functions/auth-login',
    '/.netlify/functions/auth-logout'
  ];

  if (publicPaths.some((allowed) => path === allowed || path.startsWith(`${allowed}/`))) {
    return context.next();
  }

  const cookies = parseCookies(request.headers.get('cookie'));
  if (await isValidToken(cookies[COOKIE_NAME])) {
    return context.next();
  }

  const next = `${url.pathname}${url.search}`;
  const loginUrl = new URL('/login.html', url.origin);
  loginUrl.searchParams.set('next', next);
  return Response.redirect(loginUrl, 302);
};
