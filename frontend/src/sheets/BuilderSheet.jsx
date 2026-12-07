import { useMemo, useState } from 'react';
import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { addToOutfit, ROLE_LABEL } from '../lib/roles.js';
import { activeFilterCount, applyFilters, matchesQuery } from '../lib/filters.js';
import { priceView } from '../lib/currency.js';

const TABS = ['All', 'Liked', 'Added', 'Wardrobe'];

/** Create outfit / Add garments (spec §15). One garment per role; picking an occupied role replaces it (Undo). */
export default function BuilderSheet({ onClose, closing, isTop, mode = 'create' }) {
  const { state } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const initial = mode === 'add' && state.result ? state.result.garments : [];
  const [sel, setSel] = useState(initial);
  const [tab, setTab] = useState('All');
  const [q, setQ] = useState('');
  const roleOf = g => {
    const p = state.products[g.productId];
    if (p?.role) return p.role;
    const cat = (p?.category || '').toLowerCase();
    if (/coat|jacket|parka|outer/.test(cat)) return 'outerwear';
    if (/jean|trouser|pant|short|skirt|bottom/.test(cat)) return 'bottom';
    if (/dress|jumpsuit|one.?piece/.test(cat)) return 'one_piece';
    if (/hoodie|sweat|knit|sweater|mid/.test(cat)) return 'mid_top';
    if (/shoe|boot|sneaker|footwear/.test(cat)) return 'shoes';
    return 'base_top';
  };
  const fcount = activeFilterCount(state.filters);

  const rows = useMemo(() => {
    const ids = new Set();
    const src = {
      All: [...state.recIds, ...state.feedIds, ...state.added, ...state.wardrobe.map(w => w.productId)],
      Liked: Object.keys(state.liked).sort((a, b) => state.liked[b] - state.liked[a]),
      Added: state.added,
      Wardrobe: state.wardrobe.map(w => w.productId)
    }[tab];
    const list = src.filter(id => !ids.has(id) && ids.add(id)).map(id => state.products[id]).filter(Boolean); // no duplicates in All
    return applyFilters(list.filter(p => matchesQuery(p, q)), state.filters, 'Recommended', state.rates);
  }, [tab, q, state.recIds, state.feedIds, state.added, state.wardrobe, state.liked, state.products, state.filters, state.rates]);

  const pick = p => {
    const exists = sel.find(g => g.productId === p.id);
    if (exists) { setSel(sel.filter(g => g !== exists)); return; }
    const item = { productId: p.id, color: p.colors?.[0]?.name || null, size: state.wardrobe.find(w => w.productId === p.id)?.size || null };
    const { next, replaced } = addToOutfit(item, sel, roleOf);
    setSel(next);
    if (replaced.length) {
      const prev = sel;
      ui.toast(`Replaced ${replaced.map(r => state.products[r.productId]?.name).join(', ')}`, { action: { label: 'Undo', onClick: () => setSel(prev) } });
    }
  };

  const origin = p => {
    if (state.wardrobe.some(w => w.productId === p.id)) return 'Wardrobe';
    if (state.added.includes(p.id)) return 'Added';
    if (state.liked[p.id]) return 'Liked';
    if (state.recIds.includes(p.id)) return 'Fits you’ll like';
    return 'Discover';
  };

  const go = () => {
    onClose();
    setTimeout(() => flows.tryOn(sel, { keepImage: mode === 'add' }), 220);
  };

  const emptyText = { Liked: 'Save pieces you like', Added: 'Bring a product into Figura', Wardrobe: 'Start with something you own', All: 'No garments match' }[tab];

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} variant="tall" backdrop={mode === 'add' ? 'nested' : 'default'}
      title={mode === 'add' ? 'Add garments' : 'Create outfit'}
      footer={
        <>
          {sel.length > 0 && (
            <div className="tray" aria-label="Your outfit">
              {sel.map(g => {
                const p = state.products[g.productId];
                return (
                  <div key={g.productId} className="tray__item">
                    <Img src={p?.images?.[0]} alt={p?.name} />
                    <button className="tray__remove" aria-label={`Remove ${p?.name}`} onClick={() => setSel(sel.filter(x => x !== g))}><Icon name="close" size={10} stroke={2.6} /></button>
                  </div>
                );
              })}
            </div>
          )}
          {sel.length === 0 && <p className="note" style={{ margin: '0 0 10px', textAlign: 'center' }}>Pick one piece per layer: outerwear, top and bottom.</p>}
          <button className={`btn btn--block ${sel.length ? 'btn--light' : 'btn--glass'}`} disabled={!sel.length} onClick={go}>
            {sel.length ? `Try outfit · ${sel.length}` : 'Select garments'}
          </button>
        </>
      }>
      <div className="builder__search">
        <div className="search-field search-field--sm">
          <Icon name="search" size={14} />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search garments" aria-label="Search garments" />
        </div>
        <button className="pill builder__filter" onClick={() => ui.open('filter')}><Icon name="filter" size={13} />Filter{fcount > 0 && <span className="pill__count">{fcount}</span>}</button>
      </div>
      <div className="segmented" role="tablist" aria-label="Source">
        {TABS.map(t => <button key={t} role="tab" aria-selected={tab === t} className="segmented__btn" onClick={() => setTab(t)}>{t}</button>)}
      </div>
      <div className="label" style={{ margin: '16px 0 10px' }}>{tab === 'All' ? 'All garments' : tab} · {rows.length}</div>
      {rows.length === 0 ? (
        <div className="empty" style={{ padding: '30px 10px' }}><p>{emptyText}</p></div>
      ) : (
        <ul className="builder__list">
          {rows.map(p => {
            const selected = sel.some(g => g.productId === p.id);
            const conflict = !selected && sel.some(g => {
              const r = roleOf(g);
              return r === p.role || p.role === 'one_piece' && ['base_top', 'mid_top', 'bottom'].includes(r) || r === 'one_piece' && ['base_top', 'mid_top', 'bottom'].includes(p.role);
            });
            const pv = priceView(p.price, state.currency, state.rates);
            return (
              <li key={p.id} className={`builder__row ${selected ? 'is-selected' : ''}`}>
                <div className="builder__thumb"><Img src={p.images[0]} alt="" /></div>
                <div className="builder__info">
                  <span className="builder__name ellipsis">{p.name}</span>
                  <span className="builder__meta ellipsis">{ROLE_LABEL[p.role]} · {origin(p)}{pv.main ? ` · ${pv.main}` : ''}</span>
                </div>
                <button className={`builder__action ${selected ? 'is-on' : ''}`} onClick={() => pick(p)} aria-pressed={selected}
                  aria-label={selected ? `${p.name} selected, tap to remove` : conflict ? `Replace ${ROLE_LABEL[p.role].toLowerCase()} with ${p.name}` : `Add ${p.name}`}>
                  {selected ? <Icon name="check" size={15} stroke={2.6} /> : conflict ? `Replace ${ROLE_LABEL[p.role].toLowerCase()}` : <><Icon name="plus" size={11} stroke={2.6} />{ROLE_LABEL[p.role]}</>}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </Sheet>
  );
}
