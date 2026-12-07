import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useRef } from 'react';
import { storage } from '../lib/storage.js';
import { detectCurrency } from '../lib/currency.js';
import { EMPTY_FILTERS } from '../lib/filters.js';
import { config } from '../config.js';
import { authApi, catalogApi, meApi, ratesApi } from '../api/index.js';

const KEY = 'figura:v1';
const PREFS_KEY = 'figura:prefs:v1';

const initial = {
  booted: false,
  introSeen: false,
  user: null,
  guestTryOnsUsed: 0,
  photo: null, // { id, url }
  measurements: null,
  measurementsEdited: {},
  measurementsOutdated: false,
  currency: null,
  currencyConfirmed: false,
  rates: null,
  fitPref: 'regular',
  products: {},
  feedIds: [],
  recIds: [],
  facets: null,
  feedStatus: 'idle',
  recStatus: 'idle',
  liked: {}, // productId -> timestamp
  added: [], // imported productIds
  wardrobe: [], // { id, productId, size }
  outfits: [], // { id, name, date, garments: [{productId,color,size}], image }
  filters: EMPTY_FILTERS,
  sort: 'Recommended',
  result: null
};

function reducer(state, a) {
  switch (a.type) {
    case 'patch': return { ...state, ...a.patch };
    case 'products': {
      const products = { ...state.products };
      a.items.forEach(p => { products[p.id] = { ...products[p.id], ...p }; });
      return { ...state, products };
    }
    case 'like': {
      const liked = { ...state.liked };
      if (a.on) liked[a.id] = Date.now(); else delete liked[a.id];
      return { ...state, liked };
    }
    case 'result': return { ...state, result: a.result === null ? null : { ...state.result, ...a.result } };
    case 'reset-account': return { ...initial, booted: true, introSeen: true, products: state.products, feedIds: state.feedIds, facets: state.facets, rates: state.rates, feedStatus: state.feedStatus, currency: state.currency };
    default: return state;
  }
}

function load() {
  const prefs = storage.get(PREFS_KEY, {});
  const data = config.useMocks ? storage.get(KEY, {}) : storage.get(KEY, {});
  const s = { ...initial, ...data, ...prefs };
  s.filters = { ...EMPTY_FILTERS, ...(s.filters || {}) };
  if (!s.currency) s.currency = detectCurrency();
  // imported products must survive reloads in mock mode
  s.products = { ...(data.importedProducts || {}) };
  return s;
}

const StoreCtx = createContext(null);

export function StoreProvider({ children }) {
  const [state, dispatch] = useReducer(reducer, undefined, load);
  const stateRef = useRef(state);
  stateRef.current = state;

  // Persist. Prefs always; account data only in mock mode (server is source of truth otherwise).
  useEffect(() => {
    const prefs = { introSeen: state.introSeen, currency: state.currency, currencyConfirmed: state.currencyConfirmed, filters: state.filters, sort: state.sort, guestTryOnsUsed: state.guestTryOnsUsed, fitPref: state.fitPref };
    storage.set(PREFS_KEY, prefs);
    const importedProducts = {};
    state.added.forEach(id => { if (state.products[id]) importedProducts[id] = state.products[id]; });
    const data = { user: state.user, photo: state.photo, measurements: state.measurements, measurementsEdited: state.measurementsEdited, liked: state.liked, added: state.added, wardrobe: state.wardrobe, outfits: state.outfits, importedProducts };
    if (config.useMocks) storage.set(KEY, data);
    else storage.set(KEY, { photo: state.user ? null : state.photo, measurements: state.user ? null : state.measurements });
  }, [state.introSeen, state.currency, state.currencyConfirmed, state.filters, state.sort, state.guestTryOnsUsed, state.fitPref, state.user, state.photo, state.measurements, state.measurementsEdited, state.liked, state.added, state.wardrobe, state.outfits, state.products]);

  // Boot: rates, catalogue, signed-in user (SWA auth) and their data.
  useEffect(() => {
    let alive = true;
    ratesApi.get().then(r => alive && dispatch({ type: 'patch', patch: { rates: r.rates } })).catch(() => {});
    (async () => {
      try {
        if (!config.useMocks) {
          // iOS/Safari GIS redirect returns ?code=… — exchange before /.auth/me.
          let redirectedUser = null;
          try {
            redirectedUser = await authApi.consumeGoogleRedirectIfPresent();
            if (redirectedUser) sessionStorage.setItem('figura:google-oauth-done', '1');
          } catch (err) {
            sessionStorage.setItem('figura:google-oauth-error', err?.message || 'Google Sign-In failed. Try again.');
          }
          const user = redirectedUser || await authApi.me();
          if (user && alive) {
            dispatch({ type: 'patch', patch: { user } });
            const me = await meApi.get().catch(() => null);
            if (me && alive) {
              const productItems = Array.isArray(me.products)
                ? me.products
                : me.products && typeof me.products === 'object'
                  ? Object.values(me.products)
                  : [];
              if (productItems.length) dispatch({ type: 'products', items: productItems });
              const liked = Array.isArray(me.liked)
                ? Object.fromEntries(me.liked.filter(Boolean).map((id, i) => [id, i + 1]))
                : (me.liked && typeof me.liked === 'object' ? me.liked : {});
              const measurementsEdited =
                me.measurementsEdited && typeof me.measurementsEdited === 'object' && !Array.isArray(me.measurementsEdited)
                  ? me.measurementsEdited
                  : {};
              const photo = me.photo
                ? { id: me.photo.id || me.photo.photoId, photoId: me.photo.photoId || me.photo.id, url: me.photo.url }
                : null;
              const wardrobe = (me.wardrobe || []).map(w => {
                const imageAssetId = w.imageAssetId || w.image_asset_id || null;
                if (!imageAssetId) return w;
                return { ...w, imageAssetId, image: `/api/media/assets/${imageAssetId}` };
              });
              dispatch({ type: 'patch', patch: {
                photo, measurements: me.measurements || null, measurementsEdited,
                liked, added: me.added || [], wardrobe, outfits: me.outfits || [],
                currency: me.currency || stateRef.current.currency
              } });
            }
          }
        }
      } catch {
        // Boot must not take down the whole tree if /me shape is wrong.
      }
      if (alive) dispatch({ type: 'patch', patch: { booted: true } });
    })();
    return () => { alive = false; };
  }, []);

  const loadFeed = useCallback(async () => {
    if (stateRef.current.feedStatus === 'loading') return;
    dispatch({ type: 'patch', patch: { feedStatus: 'loading' } });
    try {
      const { items, facets } = await catalogApi.list();
      dispatch({ type: 'products', items });
      dispatch({ type: 'patch', patch: { feedIds: items.map(p => p.id), facets, feedStatus: 'ready' } });
    } catch {
      dispatch({ type: 'patch', patch: { feedStatus: 'error' } });
    }
  }, []);

  const loadRecs = useCallback(async () => {
    dispatch({ type: 'patch', patch: { recStatus: 'loading' } });
    try {
      const { items } = await catalogApi.recommendations();
      dispatch({ type: 'products', items });
      dispatch({ type: 'patch', patch: { recIds: items.map(p => p.id), recStatus: 'ready' } });
    } catch {
      dispatch({ type: 'patch', patch: { recStatus: 'error' } });
    }
  }, []);

  const api = useMemo(() => ({
    dispatch,
    get: () => stateRef.current,
    patch: patch => dispatch({ type: 'patch', patch }),
    addProducts: items => dispatch({ type: 'products', items }),
    setResult: result => dispatch({ type: 'result', result }),
    loadFeed,
    loadRecs
  }), [loadFeed, loadRecs]);

  const value = useMemo(() => ({ state, ...api }), [state, api]);
  return <StoreCtx.Provider value={value}>{children}</StoreCtx.Provider>;
}

export function useStore() {
  const ctx = useContext(StoreCtx);
  if (!ctx) throw new Error('useStore outside StoreProvider');
  return ctx;
}

/** Products list helper: resolve ids to products, skipping unknown. */
export function useProducts(ids) {
  const { state } = useStore();
  return useMemo(() => ids.map(id => state.products[id]).filter(Boolean), [ids, state.products]);
}
