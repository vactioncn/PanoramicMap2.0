const crypto = require('crypto');

const COOKIE_NAME = 'landscape_auth';
const DEFAULT_SESSION_DAYS = 7;

function json(statusCode, payload, headers = {}) {
  return {
    statusCode,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      ...headers
    },
    body: JSON.stringify(payload)
  };
}

function normalizePhone(value) {
  return String(value || '').replace(/\D/g, '');
}

function whitelist() {
  return new Set(
    String(process.env.AUTH_PHONE_WHITELIST || '')
      .split(/[\s,，;；|]+/)
      .map(normalizePhone)
      .filter(Boolean)
  );
}

function base64url(value) {
  return Buffer.from(value)
    .toString('base64')
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/g, '');
}

function sign(data, secret) {
  return crypto
    .createHmac('sha256', secret)
    .update(data)
    .digest('base64')
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/g, '');
}

function maskPhone(phone) {
  return phone.replace(/^(\d{3})\d+(\d{4})$/, '$1****$2');
}

function safeEqual(a, b) {
  const left = Buffer.from(String(a || ''), 'utf8');
  const right = Buffer.from(String(b || ''), 'utf8');
  return left.length === right.length && crypto.timingSafeEqual(left, right);
}

exports.handler = async function handler(event) {
  if (event.httpMethod !== 'POST') {
    return json(405, { error: 'Method not allowed' });
  }

  const secret = process.env.AUTH_SECRET || process.env.SAVE_SECRET;
  const accessPassword = String(process.env.AUTH_ACCESS_PASSWORD || '');
  const allowedPhones = whitelist();
  if (!secret || !accessPassword || !allowedPhones.size) {
    return json(500, { error: 'Missing auth environment variables' });
  }

  let body;
  try {
    body = JSON.parse(event.body || '{}');
  } catch (error) {
    return json(400, { error: 'Invalid JSON body' });
  }

  const phone = normalizePhone(body.phone);
  const passcode = String(body.passcode || '').trim();
  if (!/^1\d{10}$/.test(phone) || !passcode) {
    return json(400, { error: 'Invalid phone or passcode' });
  }

  if (!allowedPhones.has(phone) || !safeEqual(passcode, accessPassword)) {
    return json(401, { error: 'Unauthorized' });
  }

  const sessionDays = Math.max(1, Number(process.env.AUTH_SESSION_DAYS || DEFAULT_SESSION_DAYS));
  const maxAge = Math.floor(sessionDays * 24 * 60 * 60);
  const expiresAt = Math.floor(Date.now() / 1000) + maxAge;
  const payload = `${base64url(phone)}.${expiresAt}`;
  const signature = sign(payload, secret);
  const token = `${payload}.${signature}`;
  const cookie = [
    `${COOKIE_NAME}=${token}`,
    `Max-Age=${maxAge}`,
    'Path=/',
    'HttpOnly',
    'Secure',
    'SameSite=Lax'
  ].join('; ');

  return json(200, {
    ok: true,
    phone: maskPhone(phone),
    expiresAt
  }, {
    'Set-Cookie': cookie
  });
};
