import { createContext, useCallback, useContext, useEffect, useMemo, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useStore } from './store.jsx';
import { useUI } from './ui.jsx';
import { session } from '../lib/storage.js';
import { config } from '../config.js';
import { authApi, fitApi, meApi, tryOnApi } from '../api/index.js';

const FlowCtx = createContext(null);
const PENDING_KEY = 'figura:pending-action';

/**
 * Guest rules (spec §3):
 *  - one free try-on with one garment
 *  - account needed for the next try-on and for Save, Like, Wardrobe, Create outfit
 *  - changing colour counts as a new try-on
 *  - a failed try-on doesn't use up the free try-on
 * After sign-in the user continues exactly where they were (pending action).
 */
export function FlowProvider({ children }) {
  const store = useStore();
  const ui = useUI();
  const navigate = useNavigate();
  const jobRef = useRef(0);
  const { state } = store;

  const isGuest = !state.user;

  /* -------- action dispatcher (serialisable, survives the OAuth redirect) -------- */
  const runRef = useRef(null);
  const run = useCallback(action => runRef.current?.(action), []);

  const requireAccount = useCallback((action, opts = {}) => {
    if (store.get().user) { run(action); return true; }
    session.set(PENDING_KEY, action);
    ui.open('signIn', { pending: action, reason: opts.reason });
    return false;
  }, [store, ui, run]);

  const finishSignIn = useCallback(async (user, pending) => {
    if (pending) session.set(PENDING_KEY, pending);
    store.patch({ user });
    // Hydrate profile/outfits/likes from /me so “profile creation” sticks.
    try {
      const me = await meApi.get();
      if (me && typeof me === 'object') {
        const patch = { user: { ...user, ...(me.user || me.profile ? { ...(me.user || {}) } : user) } };
        if (Array.isArray(me.outfits)) patch.outfits = me.outfits;
        if (Array.isArray(me.wardrobe)) patch.wardrobe = me.wardrobe;
        if (me.liked || me.likes) {
          const liked = {};
          const src = me.liked || me.likes;
          if (Array.isArray(src)) src.forEach(id => { liked[id] = true; });
          else Object.assign(liked, src);
          patch.liked = liked;
        }
        if (me.products && typeof me.products === 'object') {
          patch.products = { ...store.get().products, ...(Array.isArray(me.products)
            ? Object.fromEntries(me.products.map(p => [p.id, p]))
            : me.products) };
        }
        if (me.measurements) patch.measurements = me.measurements;
        if (me.profile) patch.profile = me.profile;
        store.patch(patch);
      }
    } catch {
      /* session cookie may still be warming; boot path will retry */
    }
    ui.closeType('signIn');
    ui.toast('You’re signed in. Your profile is saved.', { tone: 'success' });
    const p = session.get(PENDING_KEY);
    session.remove(PENDING_KEY);
    if (p) setTimeout(() => run(p), 320);
  }, [store, ui, run]);

  const signIn = useCallback(async (provider, pending) => {
    if (pending) session.set(PENDING_KEY, pending);
    const user = await authApi.signIn(provider); // may redirect away (SWA stub)
    if (user) await finishSignIn(user, pending);
  }, [finishSignIn]);

  // Resume after redirect-based sign-in (GIS redirect or Azure SWA stub).
  useEffect(() => {
    if (!state.booted) return;
    const oauthErr = sessionStorage.getItem('figura:google-oauth-error');
    if (oauthErr) {
      sessionStorage.removeItem('figura:google-oauth-error');
      ui.toast(oauthErr, { tone: 'error' });
      ui.open('signIn', { pending: session.get(PENDING_KEY) || undefined, reason: 'account' });
      return;
    }
    if (!state.user) return;
    if (sessionStorage.getItem('figura:google-oauth-done') === '1') {
      sessionStorage.removeItem('figura:google-oauth-done');
      ui.closeType('signIn');
      ui.toast('You’re signed in. Your profile is saved.', { tone: 'success' });
    }
    const p = session.get(PENDING_KEY);
    if (p) { session.remove(PENDING_KEY); setTimeout(() => run(p), 400); }
  }, [state.booted, state.user, run, ui]);

  /* -------- likes -------- */
  const toggleLike = useCallback(productId => {
    if (!store.get().user) return requireAccount({ type: 'like', productId, on: true }, { reason: 'like' });
    const on = !store.get().liked[productId];
    store.dispatch({ type: 'like', id: productId, on });
    (on ? meApi.like(productId) : meApi.unlike(productId)).catch(() => {
      store.dispatch({ type: 'like', id: productId, on: !on });
      ui.toast('Couldn’t update your likes. Try again.', { tone: 'error' });
    });
  }, [store, requireAccount, ui]);

  /* -------- try-on -------- */
  const executeTryOn = useCallback(async (garments, { keepImage = false } = {}) => {
    const s = store.get();
    const my = ++jobRef.current;
    const prev = s.result;
    store.setResult({
      garments,
      status: 'loading',
      stage: 'Getting ready…',
      guestScan: !s.user,
      staleImages: keepImage && prev?.images ? prev.images : null,
      images: keepImage ? prev?.images || null : null,
      sizes: keepImage ? prev?.sizes || {} : {},
      error: null,
      savedOutfitId: keepImage ? prev?.savedOutfitId : null,
      savedName: keepImage ? prev?.savedName : null,
      saved: false,
      startedAt: Date.now()
    });
    if (!ui.isOpen('result')) ui.open('result');
    try {
      const { jobId } = await tryOnApi.start({ photoId: s.photo?.id, garments });
      const deadline = Date.now() + config.tryOnTimeoutMs;
      for (;;) {
        if (my !== jobRef.current) return; // superseded
        const products = store.get().products;
        const r = await tryOnApi.poll(jobId, { measurements: store.get().measurements, products });
        if (my !== jobRef.current) return;
        if (r.status === 'succeeded') {
          const cur = store.get();
          const sizes = {};
          garments.forEach(g => { sizes[g.productId] = { ...(r.sizes?.[g.productId] || {}), chosen: g.size || r.sizes?.[g.productId]?.recommended || null }; });
          // Fill sizes when the try-on job omits them (BFF historically returned {}).
          const needFit = garments.filter(g => !sizes[g.productId]?.recommended && !sizes[g.productId]?.chosen);
          if (needFit.length) {
            await Promise.all(needFit.map(async g => {
              const product = store.get().products[g.productId];
              if (!product) return;
              try {
                const f = await fitApi.get({ product, measurements: store.get().measurements, preference: store.get().fitPref || 'regular' });
                sizes[g.productId] = {
                  ...sizes[g.productId],
                  recommended: f.recommended,
                  confidence: f.confidence,
                  chosen: g.size || f.recommended || null
                };
              } catch { /* keep empty; How it fits remains available */ }
            }));
          }
          store.setResult({ status: 'ready', images: r.images, sizes, staleImages: null, stage: null, sample: !!r.sample, viewIndex: 0 });
          if (!cur.user) store.patch({ guestTryOnsUsed: cur.guestTryOnsUsed + 1 });
          return;
        }
        if (r.status === 'failed') {
          store.setResult({ status: 'failed', error: r.reason || 'We couldn’t create this outfit.', staleImages: null });
          return;
        }
        store.setResult({ stage: r.stage, sizes: r.sizes ? Object.fromEntries(Object.entries(r.sizes).map(([k, v]) => [k, { ...v, chosen: garments.find(g => g.productId === k)?.size || v.recommended }])) : store.get().result?.sizes });
        if (Date.now() > deadline) throw new Error('timeout');
        await new Promise(res => setTimeout(res, config.useMocks ? 400 : config.tryOnPollMs));
      }
    } catch (e) {
      if (my !== jobRef.current) return;
      store.setResult({ status: 'failed', error: e?.code === 'offline' ? 'You’re offline. Your outfit is kept — try again when you’re back online.' : 'Something went wrong while creating your outfit.', staleImages: null });
    }
  }, [store, ui]);

  /** Entry point for every "Try on" button. */
  const tryOn = useCallback((garments, opts = {}) => {
    const s = store.get();
    const list = garments.map(g => ({ productId: g.productId, color: g.color || s.products[g.productId]?.colors?.[0]?.name || null, size: g.size || null }));
    if (!s.photo) {
      ui.open('photo', { mode: 'tryon', garments: list });
      return;
    }
    if (!s.user && (s.guestTryOnsUsed >= config.guestFreeTryOns || list.length > 1)) {
      requireAccount({ type: 'tryon', garments: list, keepImage: !!opts.keepImage }, { reason: 'tryon' });
      return;
    }
    executeTryOn(list, opts);
  }, [store, ui, requireAccount, executeTryOn]);

  const retryTryOn = useCallback(() => {
    const r = store.get().result;
    if (r?.garments) executeTryOn(r.garments);
  }, [store, executeTryOn]);

  /** Changing colour (or a garment) on the result is a new try-on; the old image is marked outdated. */
  const changeResultGarment = useCallback((productId, patch) => {
    const r = store.get().result;
    if (!r) return;
    if (patch.color && !store.get().user) return requireAccount({ type: 'result-change', productId, patch }, { reason: 'colour' });
    const garments = r.garments.map(g => (g.productId === productId ? { ...g, ...patch } : g));
    if (patch.color) executeTryOn(garments, { keepImage: true });
    else store.setResult({ garments, sizes: { ...r.sizes, [productId]: { ...r.sizes?.[productId], chosen: patch.size ?? r.sizes?.[productId]?.chosen } } });
  }, [store, requireAccount, executeTryOn]);

  /* -------- outfits -------- */
  const openOutfitBuilder = useCallback((mode = 'create') => {
    if (!store.get().user) return requireAccount({ type: 'builder', mode }, { reason: 'outfit' });
    ui.open('builder', { mode });
  }, [store, requireAccount, ui]);

  const openSave = useCallback(() => {
    if (!store.get().user) return requireAccount({ type: 'save' }, { reason: 'save' });
    ui.open('save');
  }, [store, requireAccount, ui]);

  const saveOutfit = useCallback(async (name, mode) => {
    const s = store.get();
    const r = s.result;
    if (!r?.images) throw new Error('nothing to save');
    const existing = mode === 'update' ? s.outfits.find(o => o.id === r.savedOutfitId) : null;
    const outfit = {
      id: existing?.id,
      name: name.trim() || defaultOutfitName(s.outfits),
      date: Date.now(),
      garments: r.garments.map(g => ({
        ...g,
        size: r.sizes?.[g.productId]?.chosen || g.size || null,
        role: g.role || s.products[g.productId]?.role || null,
      })),
      image: r.images[0]?.url,
      images: r.images
    };
    const saved = await meApi.saveOutfit(outfit);
    const outfits = existing ? s.outfits.map(o => (o.id === saved.id ? saved : o)) : [saved, ...s.outfits];
    store.patch({ outfits });
    store.setResult({ saved: true, savedOutfitId: saved.id, savedName: saved.name });
    return saved;
  }, [store]);

  /* -------- wardrobe -------- */
  const addToWardrobe = useCallback(async (productId, size) => {
    if (!store.get().user) return requireAccount({ type: 'wardrobe-add', productId, size }, { reason: 'wardrobe' });
    const s = store.get();
    if (s.wardrobe.some(w => w.productId === productId)) { ui.toast('Already in your wardrobe'); return; }
    const item = await meApi.addWardrobe({ productId, size });
    store.patch({ wardrobe: [item, ...store.get().wardrobe] });
    ui.toast('Added to your wardrobe', { tone: 'success' });
  }, [store, requireAccount, ui]);

  const openStylist = useCallback(context => ui.open('stylist', { context }), [ui]);

  const openProduct = useCallback((id, from) => navigate(`/product/${encodeURIComponent(id)}`, { state: { background: from } }), [navigate]);

  // the dispatcher itself
  runRef.current = action => {
    switch (action?.type) {
      case 'like': {
        if (!store.get().liked[action.productId]) store.dispatch({ type: 'like', id: action.productId, on: true });
        meApi.like(action.productId).catch(() => {});
        ui.toast('Saved to Liked garments', { tone: 'success' });
        break;
      }
      case 'tryon': executeTryOn(action.garments, { keepImage: action.keepImage }); break;
      case 'result-change': changeResultGarment(action.productId, action.patch); break;
      case 'builder': ui.open('builder', { mode: action.mode }); break;
      case 'save': if (store.get().result?.images) ui.open('save'); break;
      case 'wardrobe-add': addToWardrobe(action.productId, action.size); break;
      case 'wardrobe-photo': ui.open('wardrobeAdd'); break;
      case 'navigate': navigate(action.to); break;
      case 'account-created': navigate('/?tab=fits'); break;
      default: break;
    }
  };

  const signOut = useCallback(async () => {
    await authApi.signOut();
    store.dispatch({ type: 'reset-account' });
    navigate('/');
    ui.toast('Signed out');
  }, [store, navigate, ui]);

  const deleteAccount = useCallback(async () => {
    await meApi.deleteAccount();
    store.dispatch({ type: 'reset-account' });
    navigate('/');
    ui.toast('Your account and photo have been deleted');
  }, [store, navigate, ui]);

  const value = useMemo(() => ({
    isGuest, requireAccount, signIn, signOut, deleteAccount, toggleLike, tryOn, retryTryOn, changeResultGarment,
    openOutfitBuilder, openSave, saveOutfit, addToWardrobe, openStylist, openProduct, run, finishSignIn
  }), [isGuest, requireAccount, signIn, signOut, deleteAccount, toggleLike, tryOn, retryTryOn, changeResultGarment, openOutfitBuilder, openSave, saveOutfit, addToWardrobe, openStylist, openProduct, run, finishSignIn]);

  return <FlowCtx.Provider value={value}>{children}</FlowCtx.Provider>;
}

export function useFlows() {
  const c = useContext(FlowCtx);
  if (!c) throw new Error('useFlows outside FlowProvider');
  return c;
}

export function defaultOutfitName(outfits) {
  const d = new Date();
  const base = `Outfit · ${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}`;
  const n = outfits.filter(o => o.name.startsWith(base)).length;
  return n ? `${base} (${n + 1})` : base;
}
