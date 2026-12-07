import { useCallback } from 'react';
import { Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { ProductCard } from '../components/ProductCard.jsx';
import { PageHeader } from './MyFigura.jsx';
import { convert, formatMoney } from '../lib/currency.js';
import { meApi } from '../api/index.js';

/** Collection detail screens (spec §23): Saved outfits, Liked, Added, Wardrobe. */
export default function Collection() {
  const { collection } = useParams();
  const { state } = useStore();
  // Guest sessions (FiguraLocalAuth) count as signed-in for wardrobe photos.
  if (!state.user && collection !== 'wardrobe') return <Navigate to="/me" replace />;
  if (collection === 'saved') return <SavedOutfits />;
  if (collection === 'liked') return <ProductGrid title="My liked outfits" ids={Object.keys(state.liked).sort((a, b) => state.liked[b] - state.liked[a])} empty="Save pieces you like" />;
  if (collection === 'added') return <ProductGrid title="Added products" ids={state.added} empty="Bring a product into Figura" action="import" />;
  if (collection === 'wardrobe') return <Wardrobe />;
  return <Navigate to="/me" replace />;
}

function ProductGrid({ title, ids, empty, action }) {
  const { state } = useStore();
  const flows = useFlows();
  const navigate = useNavigate();
  const location = useLocation();
  const onOpen = useCallback(p => flows.openProduct(p.id, location), [flows, location]);
  const onLike = useCallback(p => flows.toggleLike(p.id), [flows]);
  const onTryOn = useCallback(p => flows.tryOn([{ productId: p.id }]), [flows]);
  const list = ids.map(id => state.products[id]).filter(Boolean);
  return (
    <div className="me">
      <PageHeader title={title} back="/me" right={action === 'import' ? <button className="pill" onClick={() => navigate('/search')}><Icon name="plus" size={12} />Add product</button> : null} />
      <main className="page" style={{ paddingTop: 8 }}>
        {list.length === 0 ? (
          <div className="empty"><h3>{empty}</h3>{action === 'import' && <button className="btn btn--light btn--md" onClick={() => navigate('/search')}>Paste a product link</button>}</div>
        ) : (
          <div className="grid">{list.map(p => <ProductCard key={p.id} product={p} liked={!!state.liked[p.id]} onOpen={onOpen} onLike={onLike} onTryOn={onTryOn} />)}</div>
        )}
      </main>
    </div>
  );
}

function SavedOutfits() {
  const { state } = useStore();
  const ui = useUI();
  return (
    <div className="me">
      <PageHeader title="My try ons" back="/me" />
      <main className="page">
        <h2 className="fits__title">Your fits</h2>
        <p className="label" style={{ marginBottom: 16 }}>Every try-on, every size, every store — saved</p>
        {state.outfits.length === 0 ? (
          <div className="empty"><h3>Your outfits will appear here</h3><p>Try something on and tap Save on the result.</p></div>
        ) : (
          <ul className="fits">
            {state.outfits.map(o => {
              const prods = o.garments.map(g => state.products[g.productId]).filter(Boolean);
              const vals = prods.map(p => convert(p.price, state.currency, state.rates));
              const known = vals.filter(v => v != null);
              return (
                <li key={o.id} className="fit-card">
                  <div className="fit-card__img"><Img src={o.image} alt="" /></div>
                  <div className="fit-card__body">
                    <div className="fit-card__top"><span className="fit-card__name ellipsis">{o.name}</span><span className="label">{new Date(o.date).toLocaleDateString('en-GB', { month: 'short', year: 'numeric' })}</span></div>
                    <span className="muted" style={{ fontSize: 12 }}>{o.garments.length} garment{o.garments.length === 1 ? '' : 's'}</span>
                    <div className="fit-card__bottom">
                      <button className="btn btn--glass btn--sm" style={{ height: 28 }} onClick={() => ui.open('savedOutfit', { outfitId: o.id })}>View</button>
                      <strong>{known.length ? (known.length < vals.length ? 'from ' : '') + formatMoney(known.reduce((a, b) => a + b, 0), state.currency) : ''}</strong>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </main>
    </div>
  );
}

function Wardrobe() {
  const { state, patch } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const location = useLocation();
  const items = state.wardrobe.map(w => {
    const product = w.productId ? state.products[w.productId] : null;
    return {
      ...w,
      product,
      name: w.name || product?.name || 'Uploaded garment',
      brand: w.brand || product?.brand || 'Your wardrobe',
      image: w.image || product?.images?.[0] || null,
    };
  }).filter(w => w.product || w.image || w.source === 'upload');
  const remove = w => ui.open('confirm', {
    title: 'Remove from wardrobe?', body: `${w.name} will be removed from Your wardrobe.`, confirm: 'Remove', danger: true,
    onConfirm: () => {
      patch({ wardrobe: state.wardrobe.filter(x => x.id !== w.id) });
      meApi.removeWardrobe(w.id).catch(() => {});
    }
  });
  return (
    <div className="me">
      <PageHeader title="Your wardrobe" back="/me" right={<button className="pill" onClick={() => ui.open('wardrobeAdd')}><Icon name="plus" size={12} />Add garment</button>} />
      <main className="page">
        {items.length === 0 ? (
          <div className="empty"><h3>Start with something you own</h3><p>Add garments you already own to style them and leave them out of outfit totals.</p><button className="btn btn--light btn--md" onClick={() => ui.open('wardrobeAdd')}>Add garment</button></div>
        ) : (
          <ul className="result-rows">
            {items.map(w => (
              <li key={w.id} className="result-row">
                <button
                  className="result-row__main"
                  onClick={() => { if (w.productId) flows.openProduct(w.productId, location); }}
                  disabled={!w.productId}
                >
                  <span className="result-row__thumb"><Img src={w.image} alt="" /></span>
                  <span className="result-row__text">
                    <span className="result-row__name ellipsis">{w.name}</span>
                    <span className="muted" style={{ fontSize: 11.5 }}>{w.brand} · {w.size ? `Size ${w.size}` : 'No size set'}</span>
                  </span>
                </button>
                <button className="icon-btn icon-btn--30" onClick={() => remove(w)} aria-label={`Remove ${w.name}`}><Icon name="trash" size={13} /></button>
                {w.productId ? (
                  <button className="btn btn--cta btn--sm" style={{ height: 32 }} onClick={() => flows.tryOn([{ productId: w.productId, size: w.size }])}>Try on</button>
                ) : (
                  <span className="muted" style={{ fontSize: 11 }}>Owned</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </main>
    </div>
  );
}
