// Single API surface for the app. Each call goes either to the Azure Functions backend
// (VITE_USE_MOCKS=false) or to an in-browser mock that follows the same contract.
// The contract is documented in README.md → "API contract".
import { config } from '../config.js';
import { http, ApiError } from './http.js';
import { hostOf, normalizeUrl } from '../lib/url.js';

const M = config.useMocks;
const wait = ms => new Promise(r => setTimeout(r, ms));
let mockMod = null;
const mock = async () => {
  if (!mockMod) {
    const [catalog, fit, stylist] = await Promise.all([import('./mock/catalog.js'), import('./mock/fit.js'), import('./mock/stylist.js')]);
    mockMod = { ...catalog, ...fit, ...stylist };
  }
  return mockMod;
};
const simulate = what => {
  try { return new URLSearchParams(location.search).get('sim') === what; } catch { return false; }
};

/* ------------------------------ Catalogue ------------------------------ */
export const catalogApi = {
  async list({ signal } = {}) {
    if (M) { const m = await mock(); await wait(450); return { items: m.CATALOG.filter(p => !p.hidden), facets: m.FACETS }; }
    return http.get('/products?limit=200', { signal });
  },
  async recommendations({ signal } = {}) {
    if (M) {
      const m = await mock(); await wait(500);
      const order = ['jay-parka', 'c03', 'c25', 'c09', 'c29', 'grid', 'c05', 'c10', 'c26', 'c18', 'c14', 'c17', 'c22', 'c27', 'c28', 'c06'];
      return { items: order.map(id => m.CATALOG.find(p => p.id === id)).filter(Boolean) };
    }
    return http.get('/me/recommendations', { signal });
  },
  async get(id) {
    if (M) { const m = await mock(); await wait(150); const p = m.CATALOG.find(x => x.id === id); if (!p) throw new ApiError('Not found', { status: 404 }); return p; }
    return http.get(`/products/${encodeURIComponent(id)}`);
  }
};

export const ratesApi = {
  async get() {
    if (M) { const m = await mock(); return { base: 'SEK', rates: m.RATES, updatedAt: Date.now() }; }
    return http.get('/rates');
  }
};

/* ------------------------------ Product import (paste a link) ------------------------------ */
export const importApi = {
  /** → { status: 'existing', product } | { status: 'preview', preview } | throws ApiError(code:'import_failed') */
  async preview(rawUrl, { signal } = {}) {
    const url = normalizeUrl(rawUrl);
    if (M) {
      const m = await mock(); await wait(1200);
      const host = hostOf(url);
      const existingByUrl = m.CATALOG.find(p => !p.hidden && hostOf(p.url) === host && url.includes(encodeURIComponent(p.name).slice(0, 8)));
      const hit = m.IMPORTABLE[host];
      if (hit?.existing) return { status: 'existing', product: m.CATALOG.find(p => p.id === hit.productId) };
      if (existingByUrl) return { status: 'existing', product: existingByUrl };
      if (hit?.template) {
        const t = m.CATALOG.find(p => p.id === hit.template);
        return { status: 'preview', preview: { url, host, store: t.store, brand: t.brand, name: t.name, price: t.price, color: t.colors[0].name, image: t.images[0] } };
      }
      throw new ApiError('This store loads its product data in a way we can’t read yet.', { code: 'import_failed', details: { url, host } });
    }
    return http.post('/import/preview', { url }, { signal, timeout: 70000 });
  },
  async commit(rawUrl) {
    const url = normalizeUrl(rawUrl);
    if (M) {
      const m = await mock(); await wait(900);
      const hit = m.IMPORTABLE[hostOf(url)];
      const t = m.CATALOG.find(p => p.id === hit?.template);
      if (!t) throw new ApiError('Import failed', { code: 'import_failed' });
      return { ...t, id: 'imp-' + t.id, hidden: false, imported: true, importedFrom: url, url, addedAt: Date.now() };
    }
    return http.post('/import', { url }, { timeout: 70000 });
  }
};

/* ------------------------------ Personal photo ------------------------------ */
export const photoApi = {
  /**
   * Upload flow on Azure: POST /photos/upload-url → PUT to Blob Storage (SAS) → POST /photos/{id}/validate.
   * Resolves { photoId, url, status: 'accepted'|'rejected', reason?, measurements? }
   */
  async upload(img) {
    if (M) {
      const m = await mock(); await wait(1800);
      if (simulate('photo-fail')) return { status: 'rejected', reason: 'We couldn’t see your whole body. Make sure your head and feet are in the photo.' };
      if (img.naturalWidth > img.naturalHeight) return { status: 'rejected', reason: 'This photo is landscape. Use a portrait photo of your full body, head to toe.' };
      if (img.naturalHeight < 500) return { status: 'rejected', reason: 'This photo is too small to read. Use a sharper photo.' };
      return { status: 'accepted', photoId: 'ph_' + Date.now(), url: img.dataUrl, measurements: { ...m.DEMO_MEASUREMENTS } };
    }
    const { uploadUrl, photoId } = await http.post('/photos/upload-url', { contentType: 'image/jpeg', size: img.blob.size });
    const put = await fetch(uploadUrl, { method: 'PUT', headers: { 'x-ms-blob-type': 'BlockBlob', 'Content-Type': 'image/jpeg' }, body: img.blob });
    if (!put.ok) throw new ApiError('Upload failed', { status: put.status, retryable: true });
    return http.post(`/photos/${photoId}/validate`, {}, { timeout: 45000 });
  }
};

/* ------------------------------ Try-on (async job) ------------------------------ */
const mockJobs = new Map();
export const tryOnApi = {
  /** garments: [{ productId, color, size? }] → { jobId } */
  async start({ photoId, garments }) {
    if (M) {
      await wait(250);
      const jobId = 'job_' + Math.random().toString(36).slice(2);
      mockJobs.set(jobId, { garments, started: Date.now(), fail: simulate('tryon-fail') });
      return { jobId };
    }
    return http.post('/tryon', { photoId, garments });
  },
  /** → { status: 'queued'|'running'|'succeeded'|'failed', stage, images?, sizes?, reason? } */
  async poll(jobId, { measurements, products } = {}) {
    if (M) {
      const m = await mock();
      const job = mockJobs.get(jobId);
      if (!job) throw new ApiError('Job not found', { status: 404 });
      const el = Date.now() - job.started;
      if (el < 900) return { status: 'queued', stage: 'Getting ready…' };
      if (el < 2600) return { status: 'running', stage: 'Creating your outfit…' };
      if (job.fail) return { status: 'failed', reason: 'We couldn’t create this outfit. Your free try-on hasn’t been used.' };
      const sizes = {};
      job.garments.forEach(g => {
        const p = products?.[g.productId];
        if (p) { const r = m.recommendSize(p, measurements); sizes[g.productId] = { recommended: r.recommended, confidence: r.confidence }; }
      });
      if (el < 3800) return { status: 'running', stage: 'Finding your size…', sizes };
      const hasParka = job.garments.some(g => g.productId === 'jay-parka' && (!g.color || g.color === 'Black'));
      const images = hasParka
        ? [{ view: 'Front', url: '/assets/tryon/vto4.webp' }, { view: 'Side', url: '/assets/tryon/vto5.webp' }, { view: 'Back', url: '/assets/tryon/vto6.webp' }]
        : [{ view: 'Front', url: job.garments.length > 1 ? '/assets/tryon/saved-outfit-1.webp' : '/assets/tryon/saved-outfit-2.webp' }];
      return { status: 'succeeded', images, sizes, sample: true };
    }
    return http.get(`/tryon/${jobId}`, { retries: 4 });
  }
};

/* ------------------------------ Fit ------------------------------ */
export const fitApi = {
  async get({ product, measurements, preference }) {
    if (M) { const m = await mock(); await wait(350); return m.recommendSize(product, measurements, preference); }
    return http.post('/fit', { productId: product.id, preference });
  }
};

/* ------------------------------ Stylist ------------------------------ */
export const stylistApi = {
  /** Body photo is never sent. Only profile + garment data. */
  async send({ mode, context, messages, state }) {
    if (M) {
      const m = await mock(); await wait(900 + Math.random() * 600);
      if (simulate('chat-fail')) throw new ApiError('Message failed', { retryable: true });
      const last = messages[messages.length - 1].text;
      return m.stylistReply({
        mode, context, text: last, products: state.products,
        measurements: state.measurements, wardrobe: state.wardrobe, facets: m.FACETS,
        fitPref: state.fitPref, liked: state.liked, outfits: state.outfits, user: state.user,
      });
    }
    const product = context?.product;
    return http.post('/stylist', {
      mode,
      conversationId: context?.conversationId || null,
      context: context ? {
        productIds: context.productIds || (product?.id ? [product.id] : null),
        colors: context.colors || null,
        sizes: context.sizes || null,
        color: context.color || null,
        product: product ? {
          id: product.id,
          name: product.name,
          brand: product.brand,
          category: product.category,
          store: product.store,
          colors: product.colors,
          images: product.images?.slice?.(0, 2) || product.images || [],
        } : null,
      } : null,
      messages: messages.map(x => ({ role: x.role, text: x.text })),
      // Full client profile so the stylist can personalize replies.
      state: state ? {
        measurements: state.measurements || null,
        fitPref: state.fitPref || null,
        user: state.user || null,
        liked: state.liked || [],
        outfits: state.outfits || [],
        wardrobe: state.wardrobe || [],
      } : null,
    }, { timeout: 45000 });
  }
};

/* ------------------------------ Me (account data) ------------------------------ */
// In mock mode the client store is the source of truth (persisted locally), so these resolve.
const ok = (v = { ok: true }, ms = 300) => wait(ms).then(() => v);
export const meApi = {
  get: () => (M ? ok(null, 50) : http.get('/me')),
  updateProfile: patch => (M ? ok(patch) : http.patch('/me/profile', patch)),
  like: id => (M ? ok() : http.put(`/me/likes/${encodeURIComponent(id)}`)),
  unlike: id => (M ? ok() : http.del(`/me/likes/${encodeURIComponent(id)}`)),
  saveOutfit: outfit => (M ? (simulate('save-fail') ? wait(700).then(() => { throw new ApiError('Save failed', { retryable: true }); }) : ok({ ...outfit, id: outfit.id || 'o_' + Date.now() }, 700)) : outfit.id ? http.put(`/me/outfits/${outfit.id}`, outfit) : http.post('/me/outfits', outfit)),
  deleteOutfit: id => (M ? ok() : http.del(`/me/outfits/${id}`)),
  addWardrobe: item => (M ? ok({ ...item, id: 'w_' + Date.now() }) : http.post('/me/wardrobe', item)),
  async uploadWardrobePhoto(img) {
    if (M) {
      await wait(900);
      return { id: 'w_' + Date.now(), productId: null, name: 'Uploaded garment', image: img.dataUrl, source: 'upload', status: 'processing' };
    }
    const { uploadUrl, assetId } = await http.post('/media/uploads', { kind: 'garment', contentType: 'image/jpeg', size: img.blob.size });
    const put = await fetch(uploadUrl, { method: 'PUT', headers: { 'x-ms-blob-type': 'BlockBlob', 'Content-Type': 'image/jpeg' }, body: img.blob });
    if (!put.ok) throw new ApiError('Upload failed', { status: put.status, retryable: true });
    return http.post('/me/wardrobe', { imageAssetIds: [assetId] });
  },
  removeWardrobe: id => (M ? ok() : http.del(`/me/wardrobe/${id}`)),
  deletePhoto: () => (M ? ok() : http.del('/me/photo')),
  deleteAccount: () => (M ? ok(undefined, 600) : http.del('/me')),
  requestStore: body => (M ? ok(undefined, 500) : http.post('/stores/requests', body))
};

/* ------------------------------ Auth ------------------------------ */
// Google: GIS id_token → POST /api/auth/google (sets FiguraLocalAuth cookie).
// Falls back to SWA /.auth/login/google stub when VITE_GOOGLE_CLIENT_ID is unset.
export const authApi = {
  async me() {
    if (M) return null;
    try {
      // /.auth/me lives at the site root, not under /api.
      const r = await fetch('/.auth/me', { credentials: 'same-origin' }).then(x => (x.ok ? x.json() : null));
      return r?.clientPrincipal ? principalToUser(r.clientPrincipal) : null;
    } catch { return null; }
  },
  async signIn(provider) {
    if (M) { await wait(800); if (simulate('auth-fail')) throw new ApiError('Sign-in failed', { code: 'auth_failed' }); return { id: 'u_demo', name: null, provider }; }
    if (provider === 'apple') {
      throw new ApiError('Apple Sign-In is coming soon.', { code: 'provider_not_implemented' });
    }
    // Dev stub / SWA emulator when GIS client id is not configured.
    const back = location.pathname + location.search;
    location.assign(`/.auth/login/${provider}?post_login_redirect_uri=${encodeURIComponent(back)}`);
    return new Promise(() => {}); // page navigates away
  },
  async completeGoogleSignIn(idToken) {
    const r = await http.post('/auth/google', { idToken }, { timeout: 30000 });
    return r.user || { id: 'u_google', provider: 'google' };
  },
  /** Prefer full-page redirect on iOS/Safari — GIS popups race and look like failures. */
  prefersGoogleRedirect() {
    if (typeof navigator === 'undefined') return false;
    const ua = navigator.userAgent || '';
    const iOS = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    const safari = /Safari/.test(ua) && !/Chrome|CriOS|FxiOS|EdgiOS|OPiOS/.test(ua);
    const standalone = window.matchMedia?.('(display-mode: standalone)')?.matches || navigator.standalone;
    return iOS || safari || !!standalone;
  },
  googleRedirectUri() {
    return `${location.origin}/`;
  },
  /**
   * After GIS redirect UX, URL may contain ?code=… — exchange it for the session cookie.
   * Returns the user on success, null if there was no redirect code.
   */
  async consumeGoogleRedirectIfPresent() {
    if (typeof location === 'undefined') return null;
    let params;
    try { params = new URLSearchParams(location.search); } catch { return null; }
    const code = params.get('code');
    const err = params.get('error');
    const looking = sessionStorage.getItem('figura:google-oauth') === '1';
    if (!code && !err) return null;
    if (!looking && !code) return null;
    // Strip OAuth params from the address bar so refresh doesn’t reuse the code.
    try {
      const clean = new URL(location.href);
      ['code', 'scope', 'authuser', 'prompt', 'error', 'error_description', 'state'].forEach(k => clean.searchParams.delete(k));
      history.replaceState(null, '', clean.pathname + clean.search + clean.hash);
    } catch { /* ignore */ }
    sessionStorage.removeItem('figura:google-oauth');
    if (err) {
      throw new ApiError(err === 'access_denied' ? 'Google Sign-In was cancelled.' : `Google Sign-In failed (${err}).`, { code: 'auth_failed' });
    }
    if (!code) return null;
    const r = await http.post('/auth/google', { code, redirectUri: authApi.googleRedirectUri() }, { timeout: 30000 });
    return r.user || { id: 'u_google', provider: 'google' };
  },
  /** Custom Figura Google button → GIS auth code → BFF session cookie. */
  async signInWithGoogle() {
    if (!config.googleClientId) {
      throw new ApiError('Google Sign-In is not configured.', { code: 'auth_misconfigured' });
    }
    await authApi.loadGoogleScript();
    if (!window.google?.accounts?.oauth2?.initCodeClient) {
      throw new ApiError('Google Sign-In failed to load. Refresh and try again.', { code: 'auth_failed' });
    }
    const useRedirect = authApi.prefersGoogleRedirect();
    if (useRedirect) {
      sessionStorage.setItem('figura:google-oauth', '1');
      const client = window.google.accounts.oauth2.initCodeClient({
        client_id: config.googleClientId,
        scope: 'openid email profile',
        ux_mode: 'redirect',
        redirect_uri: authApi.googleRedirectUri(),
        state: 'figura_google',
        callback: () => {}
      });
      client.requestCode();
      return new Promise(() => {}); // page navigates away
    }
    const code = await new Promise((resolve, reject) => {
      let settled = false;
      let gotCode = false;
      const finish = (err, value) => {
        if (settled) return;
        settled = true;
        if (err) reject(err);
        else resolve(value);
      };
      try {
        const client = window.google.accounts.oauth2.initCodeClient({
          client_id: config.googleClientId,
          scope: 'openid email profile',
          ux_mode: 'popup',
          callback: resp => {
            if (resp?.error) {
              finish(new ApiError(resp.error === 'access_denied' || resp.error === 'popup_closed_by_user'
                ? 'Google Sign-In was cancelled.'
                : `Google Sign-In failed (${resp.error}).`, { code: 'auth_failed' }));
              return;
            }
            if (!resp?.code) {
              finish(new ApiError('Google Sign-In didn’t return a code. Try again.', { code: 'auth_failed' }));
              return;
            }
            gotCode = true;
            finish(null, resp.code);
          },
          error_callback: err => {
            // iOS often fires popup_closed after a successful code — ignore if we already won.
            if (gotCode || settled) return;
            const soft = err?.type === 'popup_closed';
            const fail = () => {
              if (gotCode || settled) return;
              const msg = err?.type === 'popup_closed' || err?.type === 'popup_failed_to_open'
                ? 'Allow popups for Figura, then try Google again.'
                : (err?.message || 'Google Sign-In failed. Try again.');
              finish(new ApiError(msg, { code: 'auth_failed' }));
            };
            if (soft) setTimeout(fail, 600);
            else fail();
          }
        });
        client.requestCode();
      } catch (e) {
        finish(e instanceof Error ? e : new ApiError('Google Sign-In failed.', { code: 'auth_failed' }));
      }
    });
    const r = await http.post('/auth/google', { code, redirectUri: 'postmessage' }, { timeout: 30000 });
    return r.user || { id: 'u_google', provider: 'google' };
  },
  loadGoogleScript() {
    if (window.google?.accounts?.oauth2) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const existing = document.querySelector('script[data-figura-gis]');
      if (existing) {
        existing.addEventListener('load', () => resolve());
        existing.addEventListener('error', () => reject(new Error('gis_load_failed')));
        // Script may already be loaded
        if (window.google?.accounts?.oauth2) resolve();
        return;
      }
      const s = document.createElement('script');
      s.src = 'https://accounts.google.com/gsi/client';
      s.async = true;
      s.defer = true;
      s.dataset.figuraGis = '1';
      s.onload = () => resolve();
      s.onerror = () => reject(new Error('gis_load_failed'));
      document.head.appendChild(s);
    });
  },
  async signOut() {
    if (M) return;
    location.assign('/.auth/logout?post_logout_redirect_uri=/');
  }
};

function principalToUser(p) {
  const claim = t => p.claims?.find(c => c.typ === t)?.val;
  return { id: p.userId, name: claim('name') || null, email: p.userDetails, provider: p.identityProvider };
}

