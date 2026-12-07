import { useCallback, useEffect, useLayoutEffect, useMemo } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { Header } from '../components/Header.jsx';
import { CardSkeleton, ProductCard } from '../components/ProductCard.jsx';
import { Icon } from '../components/Icon.jsx';
import { activeFilterCount, applyFilters, EMPTY_FILTERS } from '../lib/filters.js';
import { formatMoney } from '../lib/currency.js';
import { session } from '../lib/storage.js';

export default function Feed() {
  const { state, loadFeed, loadRecs, patch } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const location = useLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') === 'fits' || (!params.get('tab') && state.user) ? 'fits' : 'discover';
  const setTab = t => setParams(p => { p.set('tab', t); return p; }, { replace: true });

  useEffect(() => { if (state.feedStatus === 'idle') loadFeed(); }, [state.feedStatus, loadFeed]);
  useEffect(() => { if (state.user && state.recStatus === 'idle') loadRecs(); }, [state.user, state.recStatus, loadRecs]);

  // Restore grid scroll when coming back (detail is an overlay so this mainly covers search / MyFigura).
  useLayoutEffect(() => {
    const y = session.get('figura:feed-scroll:' + tab, 0);
    if (y) window.scrollTo(0, y);
    const save = () => session.set('figura:feed-scroll:' + tab, window.scrollY);
    window.addEventListener('pagehide', save);
    return () => { save(); window.removeEventListener('pagehide', save); };
  }, [tab]);

  const ids = tab === 'fits' ? state.recIds : state.feedIds;
  const status = tab === 'fits' ? state.recStatus : state.feedStatus;
  const list = useMemo(
    () => applyFilters(ids.map(id => state.products[id]).filter(Boolean).concat(tab === 'discover' ? state.added.map(id => state.products[id]).filter(Boolean) : []), state.filters, state.sort, state.rates),
    [ids, state.products, state.filters, state.sort, state.rates, state.added, tab]
  );

  const onOpen = useCallback(p => flows.openProduct(p.id, location), [flows, location]);
  const onLike = useCallback(p => flows.toggleLike(p.id), [flows]);
  const onTryOn = useCallback(p => flows.tryOn([{ productId: p.id }]), [flows]);
  const count = activeFilterCount(state.filters);
  const locked = tab === 'fits' && !state.user;

  return (
    <div className="feed">
      <header className="header">
        <Header />
        <div className="tabs" role="tablist" aria-label="Feed">
          <button role="tab" className="tab" aria-selected={tab === 'fits'} onClick={() => setTab('fits')}>Fits you’ll like</button>
          <button role="tab" className="tab" aria-selected={tab === 'discover'} onClick={() => setTab('discover')}>Discover</button>
        </div>
      </header>

      <div className="toolbar">
        <button className="pill" onClick={() => ui.open('sort')}><Icon name="sort" size={13} />Sort</button>
        <button className="pill" onClick={() => ui.open('filter')} aria-label={`Filter${count ? `, ${count} active` : ''}`}>
          <Icon name="filter" size={13} />Filter{count > 0 && <span className="pill__count">{count}</span>}
        </button>
        <span className="spacer" />
        <button className="pill pill--light" onClick={() => flows.openOutfitBuilder('create')}><Icon name="plus" size={13} stroke={2.4} />Create outfit</button>
      </div>

      <ActiveFilters filters={state.filters} sort={state.sort} currency={state.currency} rates={state.rates}
        onChange={f => patch({ filters: f })} onSort={s => patch({ sort: s })} />

      <main className="page">
        {locked ? (
          <div className="locked">
            <div className="grid locked__blur" aria-hidden="true">
              {state.feedIds.slice(0, 6).map(id => state.products[id]).filter(Boolean).map(p => (
                <ProductCard key={p.id} product={p} onOpen={() => {}} onLike={() => {}} onTryOn={() => {}} />
              ))}
              {state.feedStatus !== 'ready' && Array.from({ length: 6 }, (_, i) => <CardSkeleton key={i} />)}
            </div>
            <div className="locked__panel">
              <img src="/assets/figura-symbol.webp" alt="" width="40" height="40" />
              <h2>Fits you’ll like</h2>
              <p>Discover pieces that suit your style, find your size and try them on — without uploading your photo again.</p>
              <button className="btn btn--light btn--md" onClick={() => startAccount(ui, state)}>Create account</button>
            </div>
          </div>
        ) : status === 'error' ? (
          <div className="empty">
            <Icon name="offline" size={28} />
            <h3>We couldn’t load the feed</h3>
            <p>Check your connection and try again.</p>
            <button className="btn btn--light btn--md" onClick={tab === 'fits' ? loadRecs : loadFeed}>Try again</button>
          </div>
        ) : status !== 'ready' ? (
          <div className="grid" aria-busy="true">{Array.from({ length: 8 }, (_, i) => <CardSkeleton key={i} />)}</div>
        ) : list.length === 0 ? (
          <div className="empty">
            <h3>No products match your filters</h3>
            <p>Try removing a filter or raising the max price.</p>
            <button className="btn btn--light btn--md" onClick={() => patch({ filters: EMPTY_FILTERS })}>Clear filters</button>
          </div>
        ) : (
          <div className="grid">
            {list.map((p, i) => (
              <ProductCard key={p.id} product={p} liked={!!state.liked[p.id]} onOpen={onOpen} onLike={onLike} onTryOn={onTryOn} eager={i < 4} />
            ))}
          </div>
        )}
        {tab === 'fits' && state.user && !state.photo && status === 'ready' && (
          <div className="inline-note">
            <span>Add your photo to see these on you.</span>
            <button className="link-btn" onClick={() => ui.open('photo', { mode: 'update' })}>Upload photo</button>
          </div>
        )}
        {state.user && tab === 'fits' && (
          <p className="note" style={{ textAlign: 'center', marginTop: 28 }}>
            <button className="link-btn" onClick={() => navigate('/me')}>Go to MyFigura</button>
          </p>
        )}
      </main>
    </div>
  );
}

/** Create account → photo upload (path A). If a photo already exists, go straight to sign-in. */
export function startAccount(ui, state) {
  if (state.photo) ui.open('signIn', { pending: { type: 'account-created' }, reason: 'account' });
  else ui.open('photo', { mode: 'account' });
}

export function ActiveFilters({ filters, sort, onChange, onSort, currency, rates }) {
  const chips = [];
  ['category', 'brand', 'store', 'color', 'material'].forEach(k => (filters[k] || []).forEach(v => chips.push({ k, v, label: v })));
  if (filters.maxPrice != null) {
    const amt = currency === 'SEK' || !rates?.[currency] ? filters.maxPrice : filters.maxPrice / rates[currency];
    chips.push({ k: 'maxPrice', label: 'Under ' + formatMoney(amt, rates?.[currency] ? currency : 'SEK') });
  }
  if (sort && sort !== 'Recommended') chips.push({ k: 'sort', label: sort });
  if (!chips.length) return null;
  const remove = c => {
    if (c.k === 'sort') return onSort('Recommended');
    if (c.k === 'maxPrice') return onChange({ ...filters, maxPrice: null });
    onChange({ ...filters, [c.k]: filters[c.k].filter(x => x !== c.v) });
  };
  return (
    <div className="active-filters" aria-label="Active filters">
      {chips.map(c => (
        <button key={c.k + (c.v || '')} className="chip chip--active" onClick={() => remove(c)} aria-label={`Remove filter ${c.label}`}>
          {c.label}<Icon name="close" size={11} className="chip-x" />
        </button>
      ))}
      <button className="link-btn" onClick={() => { onChange(EMPTY_FILTERS); onSort('Recommended'); }}>Clear all</button>
    </div>
  );
}
