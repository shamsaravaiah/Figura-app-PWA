import { useMemo, useState } from 'react';
import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { useStore } from '../state/store.jsx';
import { applyFilters, EMPTY_FILTERS, parseFilterQuery, PRICE_MAX_SEK, SORTS } from '../lib/filters.js';
import { formatMoney } from '../lib/currency.js';

const PREVIEW = 6;

/** One filter system shared by Discover, Fits you'll like and Search (spec §4 rule). */
export function FilterSheet({ onClose, closing, isTop }) {
  const { state, patch } = useStore();
  const [draft, setDraft] = useState(state.filters);
  const [q, setQ] = useState('');
  const [reply, setReply] = useState(null);
  const [brandQ, setBrandQ] = useState('');
  const [open, setOpen] = useState({});
  const facets = state.facets || { category: [], brand: [], store: [], color: [], material: [], colorSwatch: {} };

  const pool = useMemo(() => [...state.feedIds, ...state.added].map(id => state.products[id]).filter(Boolean), [state.feedIds, state.added, state.products]);
  const count = useMemo(() => applyFilters(pool, draft, state.sort, state.rates).length, [pool, draft, state.sort, state.rates]);

  const cur = state.rates?.[state.currency] ? state.currency : 'SEK';
  const fromSek = v => (cur === 'SEK' ? v : v / state.rates[cur]);
  const priceVal = draft.maxPrice ?? PRICE_MAX_SEK;
  const pct = ((priceVal - 300) / (PRICE_MAX_SEK - 300)) * 100;

  const toggle = (k, v) => setDraft(d => ({ ...d, [k]: d[k].includes(v) ? d[k].filter(x => x !== v) : [...d[k], v] }));
  const runQuery = e => {
    e.preventDefault();
    if (!q.trim()) return;
    const p = parseFilterQuery(q, facets);
    const keys = Object.keys(p);
    if (!keys.length) { setReply('I couldn’t find a filter in that. Try a garment, colour, material, brand, store or a max price.'); return; }
    setDraft(d => ({ ...d, ...p }));
    const parts = ['category', 'brand', 'store', 'color', 'material'].filter(k => p[k]).map(k => p[k].join(', '));
    if (p.maxPrice) parts.push('Under ' + formatMoney(fromSek(p.maxPrice), cur));
    setReply('Filtered by ' + parts.join(' · ') + '. Adjust below.');
    setQ('');
  };

  const group = ({ k, title, options, swatches, searchable }) => {
    let opts = options;
    if (searchable && brandQ) opts = opts.filter(o => o.toLowerCase().includes(brandQ.toLowerCase()));
    const all = open[k] || searchable && brandQ;
    const shown = all ? opts : opts.slice(0, PREVIEW);
    return (
      <section className="group" aria-labelledby={`fg-${k}`}>
        <div className="group__head">
          <span className="label" id={`fg-${k}`}>{title}</span>
          {opts.length > PREVIEW && !brandQ && (
            <button className="link-btn" onClick={() => setOpen(o => ({ ...o, [k]: !o[k] }))}>{open[k] ? 'Show less' : `View all (${opts.length})`}</button>
          )}
        </div>
        {searchable && (
          <div className="search-field search-field--sm" style={{ marginBottom: 10 }}>
            <Icon name="search" size={14} />
            <input value={brandQ} onChange={e => setBrandQ(e.target.value)} placeholder="Search brands" aria-label="Search brands" />
          </div>
        )}
        <div className="chip-row">
          {shown.map(o => (
            <button key={o} className="chip" aria-pressed={draft[k].includes(o)} onClick={() => toggle(k, o)}>
              {swatches?.[o] && <span className="chip__dot" style={{ background: swatches[o] }} />}{o}
            </button>
          ))}
          {!shown.length && <span className="muted" style={{ fontSize: 12 }}>No matches</span>}
        </div>
      </section>
    );
  };

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} variant="filter" showClose={false}
      head={
        <div className="sheet__head filter__head">
          <h2 className="sheet__title" id="filter-title">Filter</h2>
          <button className="link-btn" onClick={() => { setDraft(EMPTY_FILTERS); setReply(null); }}>Clear all</button>
        </div>
      }
      labelledBy="filter-title"
      footer={
        <button className="btn btn--light btn--block" onClick={() => { patch({ filters: draft }); onClose(); }} disabled={count === 0 && false}>
          {count === 0 ? 'No products — adjust filters' : `Show ${count} product${count === 1 ? '' : 's'}`}
        </button>
      }
    >
      <form className="search-field filter__ask" onSubmit={runQuery}>
        <Icon name="sparkle" size={14} />
        <input value={q} onChange={e => setQ(e.target.value)} placeholder={`e.g. black wool coat under ${formatMoney(fromSek(2000), cur)}`} aria-label="Describe what you’re looking for" />
        <button type="submit" className="filter__ask-btn" aria-label="Apply"><Icon name="arrowRight" size={14} /></button>
      </form>
      {reply && <p className="note" role="status" style={{ marginTop: 8 }}>{reply}</p>}

      <section className="group">
        <div className="group__head">
          <span className="label">Price</span>
          <span className="filter__price">{draft.maxPrice == null ? 'Any price' : 'Under ' + formatMoney(fromSek(draft.maxPrice), cur)}</span>
        </div>
        <input type="range" className="range" min={300} max={PRICE_MAX_SEK} step={100} value={priceVal} style={{ '--pct': pct + '%' }}
          aria-label="Maximum price" aria-valuetext={draft.maxPrice == null ? 'Any price' : formatMoney(fromSek(draft.maxPrice), cur)}
          onChange={e => { const v = +e.target.value; setDraft(d => ({ ...d, maxPrice: v >= PRICE_MAX_SEK ? null : v })); }} />
        <div className="filter__range-labels"><span>{formatMoney(fromSek(300), cur)}</span><span>Any price</span></div>
      </section>
      {group({ k: "category", title: "Category", options: facets.category })}
      {group({ k: "brand", title: "Brand", options: facets.brand, searchable: true })}
      {group({ k: "store", title: "Store", options: facets.store })}
      {group({ k: "color", title: "Colour", options: facets.color, swatches: facets.colorSwatch })}
      {group({ k: "material", title: "Material", options: facets.material })}
    </Sheet>
  );
}

export function SortSheet({ onClose, closing, isTop }) {
  const { state, patch } = useStore();
  const [sort, setSort] = useState(state.sort);
  const pool = [...state.feedIds, ...state.added].map(id => state.products[id]).filter(Boolean);
  const count = applyFilters(pool, state.filters, sort, state.rates).length;
  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} variant="filter" showClose={false} labelledBy="sort-title"
      head={
        <div className="sheet__head filter__head">
          <h2 className="sheet__title" id="sort-title">Sort by</h2>
          <button className="link-btn" onClick={() => setSort('Recommended')}>Clear all</button>
        </div>
      }
      footer={<button className="btn btn--light btn--block" onClick={() => { patch({ sort }); onClose(); }}>Show {count} products</button>}
    >
      <span className="label">Sort by</span>
      <div className="chip-row" role="radiogroup" aria-label="Sort by" style={{ marginTop: 10 }}>
        {SORTS.map(s => (
          <button key={s} role="radio" aria-checked={sort === s} className={`chip ${sort === s ? 'is-selected' : ''}`} onClick={() => setSort(s)}>{s}</button>
        ))}
      </div>
      <p className="note">Prices are converted to {state.currency} before comparing.</p>
    </Sheet>
  );
}
