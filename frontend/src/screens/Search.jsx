import { useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { ActiveFilters } from './Feed.jsx';
import { activeFilterCount, applyFilters, EMPTY_FILTERS, matchesQuery } from '../lib/filters.js';
import { priceView } from '../lib/currency.js';
import { hostOf, looksLikeUrl, normalizeUrl } from '../lib/url.js';
import { importApi } from '../api/index.js';
import { recommendSizeSafe } from '../lib/fitClient.js';

/** Search + paste a product link (spec §7, §10). Same Sort and Filter as the feed. */
export default function Search() {
  const { state, patch, loadFeed, addProducts } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const navigate = useNavigate();
  const location = useLocation();
  const [q, setQ] = useState(() => new URLSearchParams(location.search).get('q') || '');
  const [link, setLink] = useState({ phase: 'idle' });
  const inputRef = useRef(null);
  const isUrl = looksLikeUrl(q);

  useEffect(() => { if (state.feedStatus === 'idle') loadFeed(); }, [state.feedStatus, loadFeed]);
  useEffect(() => { inputRef.current?.focus(); }, []);
  useEffect(() => { navigate({ search: q ? `?q=${encodeURIComponent(q)}` : '' }, { replace: true, state: location.state }); }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  // Link detection → preview
  useEffect(() => {
    if (!isUrl) { setLink({ phase: 'idle' }); return; }
    const url = normalizeUrl(q);
    const ctl = new AbortController();
    const t = setTimeout(async () => {
      setLink({ phase: 'loading', url, host: hostOf(url) });
      try {
        const r = await importApi.preview(url, { signal: ctl.signal });
        if (r.status === 'existing') { addProducts([r.product]); setLink({ phase: 'existing', url, productId: r.product.id }); }
        else setLink({ phase: 'preview', url, preview: r.preview });
      } catch (e) {
        if (e.code === 'aborted') return;
        setLink({ phase: 'failed', url, host: hostOf(url), reason: e.message || 'We couldn’t read this product page.' });
      }
    }, 400);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [q, isUrl, addProducts]);

  const results = useMemo(() => {
    if (isUrl) return [];
    const all = [...state.feedIds, ...state.added].map(id => state.products[id]).filter(Boolean);
    return applyFilters(all.filter(p => matchesQuery(p, q)), state.filters, state.sort, state.rates);
  }, [q, isUrl, state.feedIds, state.added, state.products, state.filters, state.sort, state.rates]);

  const doImport = async () => {
    setLink(l => ({ ...l, phase: 'importing' }));
    try {
      const product = await importApi.commit(link.url);
      addProducts([product]);
      patch({ added: [product.id, ...state.added.filter(x => x !== product.id)] });
      ui.toast('Imported to MyFigura', { tone: 'success' });
      setLink({ phase: 'existing', url: link.url, productId: product.id, justImported: true });
      flows.openProduct(product.id, location);
    } catch (e) {
      setLink(l => ({ ...l, phase: 'failed', reason: e.message || 'Import failed.' }));
    }
  };

  const count = activeFilterCount(state.filters);
  const back = () => (window.history.length > 1 ? navigate(-1) : navigate('/'));

  return (
    <div className="search-screen">
      <header className="header">
        <div className="header__row">
          <form className="search-field" role="search" onSubmit={e => { e.preventDefault(); inputRef.current?.blur(); }}>
            <Icon name={isUrl ? 'link' : 'search'} size={15} />
            <input ref={inputRef} value={q} onChange={e => setQ(e.target.value)} placeholder="Search items or paste link" aria-label="Search items or paste link"
              inputMode="search" enterKeyHint="search" autoComplete="off" autoCapitalize="off" spellCheck="false" />
            {q && <button type="button" className="icon-btn icon-btn--plain" style={{ width: 24, height: 24 }} onClick={() => { setQ(''); inputRef.current?.focus(); }} aria-label="Clear search"><Icon name="close" size={13} /></button>}
          </form>
          <button className="btn btn--ghost btn--sm" onClick={back}>Cancel</button>
        </div>
        {!isUrl && (
          <div className="toolbar" style={{ paddingTop: 4 }}>
            <button className="pill" onClick={() => ui.open('sort')}><Icon name="sort" size={13} />Sort</button>
            <button className="pill" onClick={() => ui.open('filter')}><Icon name="filter" size={13} />Filter{count > 0 && <span className="pill__count">{count}</span>}</button>
          </div>
        )}
      </header>
      {!isUrl && <ActiveFilters filters={state.filters} sort={state.sort} currency={state.currency} rates={state.rates} onChange={f => patch({ filters: f })} onSort={s => patch({ sort: s })} />}

      <main className="page search-page">
        {isUrl ? (
          <LinkPanel link={link} onImport={doImport} onRetry={() => setQ(q + ' ')} />
        ) : state.feedStatus !== 'ready' ? (
          <div className="row-gap" style={{ padding: 20 }}><span className="spinner" style={{ width: 18, height: 18, borderWidth: 2 }} /><span className="muted">Loading…</span></div>
        ) : results.length === 0 ? (
          <div className="empty">
            <h3>No matches{q ? ` for “${q}”` : ''}</h3>
            <p>{count ? 'Try clearing filters or changing your search.' : 'Try another word, or paste a product link from any store.'}</p>
            {count > 0 && <button className="btn btn--light btn--md" onClick={() => patch({ filters: EMPTY_FILTERS })}>Clear filters</button>}
          </div>
        ) : (
          <>
            <div className="label" style={{ margin: '4px 0 12px' }}>{results.length} item{results.length === 1 ? '' : 's'}</div>
            <ul className="result-rows">
              {results.map(p => <ResultRow key={p.id} p={p} />)}
            </ul>
          </>
        )}
      </main>
    </div>
  );
}

function ResultRow({ p }) {
  const { state } = useStore();
  const flows = useFlows();
  const location = useLocation();
  const pv = priceView(p.price, state.currency, state.rates);
  const liked = !!state.liked[p.id];
  return (
    <li className="result-row">
      <button className="result-row__main" onClick={() => flows.openProduct(p.id, location)}>
        <span className="result-row__thumb"><Img src={p.images[0]} alt="" /></span>
        <span className="result-row__text">
          <span className="result-row__name ellipsis">{p.name}</span>
          <span className="muted ellipsis" style={{ fontSize: 11.5 }}>{p.brand} · {pv.main || 'Price at store'}</span>
        </span>
      </button>
      <button className="round-heart" aria-pressed={liked} aria-label={liked ? `Unlike ${p.name}` : `Like ${p.name}`} onClick={() => flows.toggleLike(p.id)}>
        <Icon name={liked ? 'heartFilled' : 'heart'} size={12} />
      </button>
      <button className="btn btn--cta btn--sm" style={{ height: 32 }} onClick={() => flows.tryOn([{ productId: p.id }])}>Try on</button>
    </li>
  );
}

function LinkPanel({ link, onImport, onRetry }) {
  const { state } = useStore();
  const flows = useFlows();
  const location = useLocation();
  if (link.phase === 'idle') return null;
  if (link.phase === 'loading') {
    return (
      <div className="link-card" role="status" aria-live="polite">
        <div className="link-card__row">
          <div className="link-card__thumb skeleton" />
          <div style={{ flex: 1 }}>
            <p className="link-card__loading">Fetching product from {link.host}…</p>
            <div className="skeleton" style={{ height: 12, width: '70%', marginBottom: 6 }} />
            <div className="skeleton" style={{ height: 10, width: '40%' }} />
          </div>
        </div>
      </div>
    );
  }
  if (link.phase === 'failed') {
    return (
      <div className="link-card" role="alert">
        <p className="link-card__title"><Icon name="info" size={15} />We couldn’t import this product</p>
        <p className="muted" style={{ fontSize: 12.5, margin: '6px 0 14px' }}>{link.reason}</p>
        <div className="row-gap">
          <button className="btn btn--light btn--sm" onClick={onRetry}>Try again</button>
          <a className="btn btn--glass btn--sm" href={link.url} target="_blank" rel="noopener noreferrer">Open original link <Icon name="external" size={12} /></a>
        </div>
      </div>
    );
  }
  if (link.phase === 'preview' || link.phase === 'importing') {
    const p = link.preview;
    const pv = priceView(p.price, state.currency, state.rates);
    return (
      <div className="link-card">
        <div className="link-card__row">
          <div className="link-card__thumb"><Img src={p.image} alt="" /></div>
          <div className="link-card__info">
            <span className="card__brand">{p.store}</span>
            <span className="link-card__name">{p.name}</span>
            <span className="link-card__price">{pv.main || 'Price at store'}</span>
            {p.color && <span className="muted" style={{ fontSize: 11 }}>Color: {p.color}</span>}
            <span className="muted" style={{ fontSize: 11 }}>From {p.host}</span>
          </div>
        </div>
        <button className="btn btn--light btn--block" style={{ marginTop: 14 }} onClick={onImport} disabled={link.phase === 'importing'}>
          {link.phase === 'importing' ? <><span className="spinner spinner--dark" />Importing…</> : 'Import to MyFigura'}
        </button>
      </div>
    );
  }
  // existing
  const p = state.products[link.productId];
  if (!p) return null;
  const pv = priceView(p.price, state.currency, state.rates);
  const liked = !!state.liked[p.id];
  const size = recommendSizeSafe(p, state.measurements);
  return (
    <div className="link-card">
      <p className="link-card__title link-card__title--ok"><Icon name="check" size={14} stroke={3} />{link.justImported ? 'In Figura' : 'This product is already in Figura'}</p>
      {!link.justImported && <p className="muted" style={{ fontSize: 12, margin: '4px 0 12px' }}>Another Figura user has imported it. Try it on or save it, no import needed.</p>}
      <button className="link-card__row link-card__row--btn" onClick={() => flows.openProduct(p.id, location)}>
        <div className="link-card__thumb"><Img src={p.images[0]} alt="" /></div>
        <div className="link-card__info">
          <span className="card__brand">{p.brand}</span>
          <span className="link-card__name">{p.name}</span>
          <span className="link-card__price">{pv.main || 'Price at store'}</span>
          <span className="muted" style={{ fontSize: 11 }}>{p.colors[0]?.name} · Sizes {p.sizes[0]?.label}–{p.sizes[p.sizes.length - 1]?.label}</span>
          <span className="muted" style={{ fontSize: 11 }}>From {p.storeDomain}</span>
        </div>
      </button>
      {size && <p className="link-card__size">Your size: <strong>{size}</strong> · based on your Figura ID</p>}
      <div className="row-gap" style={{ marginTop: 12 }}>
        <button className="round-heart round-heart--lg" aria-pressed={liked} aria-label={liked ? 'Unlike' : 'Like'} onClick={() => flows.toggleLike(p.id)}><Icon name={liked ? 'heartFilled' : 'heart'} size={14} /></button>
        <button className="btn btn--cta btn--md" style={{ flex: 1 }} onClick={() => flows.tryOn([{ productId: p.id }])}>Try on</button>
        <a className="btn btn--glass btn--md" href={p.url} target="_blank" rel="noopener noreferrer">Visit store <Icon name="external" size={12} /></a>
      </div>
    </div>
  );
}
