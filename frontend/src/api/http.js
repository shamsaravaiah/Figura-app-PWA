import { config } from '../config.js';

export class ApiError extends Error {
  constructor(message, { status = 0, code = 'network', retryable = false, details = null } = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.retryable = retryable;
    this.details = details;
  }
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

/**
 * fetch wrapper built for high traffic:
 *  - timeout via AbortController
 *  - retries idempotent requests on 429/502/503/504 & network errors with exponential backoff + jitter
 *  - honours Retry-After
 *  - in-flight de-duplication for identical GETs
 */
const inflight = new Map();

export async function request(path, { method = 'GET', body, headers, signal, retries, timeout = config.requestTimeoutMs, raw = false } = {}) {
  const url = /^https?:/.test(path) ? path : config.apiBase + path;
  const idempotent = method === 'GET' || method === 'PUT' || method === 'DELETE';
  const maxRetries = retries ?? (idempotent ? 3 : 0);
  const key = method === 'GET' && !signal ? url : null;
  if (key && inflight.has(key)) return inflight.get(key);

  const run = (async () => {
    let attempt = 0;
    for (;;) {
      const ctl = new AbortController();
      const onAbort = () => ctl.abort();
      signal?.addEventListener('abort', onAbort, { once: true });
      const timer = setTimeout(() => ctl.abort(), timeout);
      try {
        const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
        const isBlob = typeof Blob !== 'undefined' && body instanceof Blob;
        const res = await fetch(url, {
          method,
          credentials: 'same-origin',
          headers: {
            Accept: 'application/json',
            ...(body && !isForm && !isBlob ? { 'Content-Type': 'application/json' } : {}),
            ...headers
          },
          body: body == null ? undefined : isForm || isBlob ? body : JSON.stringify(body),
          signal: ctl.signal
        });
        if (res.ok) {
          if (raw) return res;
          if (res.status === 204) return null;
          const ct = res.headers.get('content-type') || '';
          return ct.includes('application/json') ? res.json() : res.text();
        }
        const retryable = [408, 429, 502, 503, 504].includes(res.status);
        if (retryable && attempt < maxRetries) {
          const ra = Number(res.headers.get('retry-after'));
          await sleep(Number.isFinite(ra) && ra > 0 ? ra * 1000 : backoff(attempt));
          attempt++;
          continue;
        }
        let payload = null;
        try { payload = await res.json(); } catch { /* not json */ }
        const msg =
          payload?.message ||
          payload?.error?.message ||
          (typeof payload?.error === 'string' ? payload.error : null) ||
          `Request failed (${res.status})`;
        const code =
          payload?.code ||
          payload?.error?.code ||
          (res.status === 401 ? 'unauthorized' : 'http');
        throw new ApiError(msg, {
          status: res.status, code, retryable, details: payload
        });
      } catch (err) {
        if (err instanceof ApiError) throw err;
        if (signal?.aborted) throw new ApiError('Cancelled', { code: 'aborted' });
        if (attempt < maxRetries) { await sleep(backoff(attempt)); attempt++; continue; }
        const offline = typeof navigator !== 'undefined' && navigator.onLine === false;
        throw new ApiError(offline ? 'You’re offline.' : 'We couldn’t reach Figura. Check your connection and try again.', { code: offline ? 'offline' : 'network', retryable: true });
      } finally {
        clearTimeout(timer);
        signal?.removeEventListener('abort', onAbort);
      }
    }
  })();

  if (key) {
    inflight.set(key, run);
    run.finally(() => inflight.delete(key)).catch(() => {});
  }
  return run;
}

function backoff(attempt) {
  const base = Math.min(8000, 400 * 2 ** attempt);
  return base / 2 + Math.random() * base / 2; // full jitter, avoids thundering herd
}

export const http = {
  get: (p, o) => request(p, { ...o, method: 'GET' }),
  post: (p, body, o) => request(p, { ...o, method: 'POST', body }),
  put: (p, body, o) => request(p, { ...o, method: 'PUT', body }),
  patch: (p, body, o) => request(p, { ...o, method: 'PATCH', body }),
  del: (p, o) => request(p, { ...o, method: 'DELETE' })
};
