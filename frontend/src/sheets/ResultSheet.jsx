import { useEffect, useState } from 'react';
import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';

const TIPS = [
  'Tip: tap How it fits to see why we picked your size.',
  'Tip: Create outfit lets you try a jacket, sweater and trousers together.',
  'Tip: paste a link from any store into search to bring it into Figura.',
  'Tip: ask the stylist “Will it fit over a thick sweater?”',
  'Tip: Save an outfit to find it again in MyFigura.'
];

/** Try-on result (spec §8 / §17). Chat, Shop this outfit and the 360° view work without an account. */
export default function ResultSheet({ onClose, closing, isTop }) {
  const { state, setResult } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const r = state.result;
  const [view, setView] = useState(0);
  useEffect(() => { setView(0); }, [r?.images]);
  if (!r) return null;

  const loading = r.status === 'loading';
  const images = r.images || [];
  const img = images[view] || images[0];
  const garments = r.garments.map(g => ({ ...g, product: state.products[g.productId] })).filter(g => g.product);
  const first = garments[0];
  const ctxLabel = first ? first.product.role === 'outerwear' ? 'jacket' : first.product.category.toLowerCase().replace(/s$/, '') : 'outfit';

  const close = () => { onClose(); setTimeout(() => setResult(null), 300); };

  return (
    <Sheet onClose={close} closing={closing} isTop={isTop} variant="result" backdrop="result" showClose={false}
      labelledBy="result-title"
      head={
        <div className="sheet__head result__head">
          <button className={`result__save ${r.saved ? 'is-saved' : ''}`} onClick={flows.openSave} disabled={!images.length || loading}
            aria-label={r.saved ? 'Outfit saved' : 'Save outfit'}>
            <Icon name={r.saved ? 'bookmarkFilled' : 'bookmark'} size={14} />{r.saved ? 'Saved' : 'Save'}
          </button>
          <h2 id="result-title" className="sr-only">Your try-on result</h2>
          <span className="spacer" />
          <button className="result__assistant" aria-label={`Ask about the ${ctxLabel}`}
            onClick={() => flows.openStylist({ productIds: garments.map(g => g.productId), colors: Object.fromEntries(garments.map(g => [g.productId, g.color])), sizes: Object.fromEntries(garments.map(g => [g.productId, r.sizes?.[g.productId]?.chosen])) })}>
            <Icon name="chat" size={16} />
          </button>
          <button className="icon-btn icon-btn--30" onClick={close} aria-label="Close result"><Icon name="close" size={14} /></button>
        </div>
      }
      footer={<button className="btn btn--light btn--block result__shop" onClick={() => ui.open('shop')} disabled={loading && !images.length}>Shop this outfit</button>}
    >
      <div className="result__stage">
        <div className="result__image" onClick={() => img && !loading && ui.open('zoom', { images, index: view })}>
          {loading ? (
            r.guestScan || !state.photo ? <Scanning photo={state.photo?.url} stage={r.stage} /> : <Building photo={state.photo?.url} stale={r.staleImages?.[0]?.url} stage={r.stage} />
          ) : r.status === 'failed' ? (
            <div className="result__failed" role="alert">
              <Icon name="info" size={22} />
              <p>{r.error}</p>
              <div className="row-gap">
                <button className="btn btn--light btn--sm" onClick={e => { e.stopPropagation(); flows.retryTryOn(); }}>Try again</button>
                <button className="btn btn--glass btn--sm" onClick={e => { e.stopPropagation(); flows.openOutfitBuilder('add'); }}>Edit outfit</button>
              </div>
            </div>
          ) : img ? (
            <>
              <Img src={img.url} alt={`You wearing ${garments.map(g => g.product.name).join(', ')}, ${img.view} view`} eager />
              <span className="result__view-label">{img.view}</span>
              {images.length > 1 && (
                <>
                  <span className="result__dots" aria-hidden="true">{images.map((_, i) => <i key={i} className={i === view ? 'on' : ''} />)}</span>
                  <button className="result__next" aria-label={`Next view (${images[(view + 1) % images.length].view})`}
                    onClick={e => { e.stopPropagation(); setView(v => (v + 1) % images.length); }}>
                    <Icon name="chevronRight" size={15} />
                  </button>
                </>
              )}
              {r.sample && <span className="result__sample">Sample image</span>}
            </>
          ) : null}
        </div>
      </div>

      <div className="label result__outfit-label">Your outfit · {garments.length} item{garments.length === 1 ? '' : 's'}</div>
      <div className="result__items">
        {garments.map(g => <OutfitItem key={g.productId} g={g} size={r.sizes?.[g.productId]} loading={loading} />)}
        <button className="result__add" onClick={() => flows.openOutfitBuilder('add')}>
          <Icon name="plus" size={14} />Add another garment to your outfit
        </button>
      </div>
    </Sheet>
  );
}

function OutfitItem({ g, size, loading }) {
  const { state } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const p = g.product;
  const liked = !!state.liked[p.id];
  const chosen = size?.chosen;
  const recommended = size?.recommended;
  return (
    <div className="outfit-item">
      <div className="outfit-item__row">
        <div className="outfit-item__thumb"><Img src={(p.colors.find(c => c.name === g.color)?.images || p.images)[0]} alt="" /></div>
        <div className="outfit-item__info">
          <div className="outfit-item__name ellipsis">{p.name}</div>
          <div className="outfit-item__meta">
            {chosen ? (
              <span className={`size-badge ${chosen === recommended ? '' : 'size-badge--plain'}`}>
                {chosen === recommended && <Icon name="check" size={10} stroke={3} />}Size {chosen}
              </span>
            ) : loading ? <span className="muted" style={{ fontSize: 11 }}>Finding your size…</span> : <span className="muted" style={{ fontSize: 11 }}>No size yet</span>}
            {g.color && <span className="muted ellipsis" style={{ fontSize: 11.5 }}>{g.color}</span>}
          </div>
        </div>
        <button className="btn btn--glass btn--sm outfit-item__fit" onClick={() => ui.open('howItFits', { productId: p.id })}>
          How it fits <Icon name="external" size={11} />
        </button>
      </div>
      <div className="outfit-item__colors">
        {p.colors.map(c => (
          <button key={c.name} className={`swatch ${c.name === g.color ? 'is-on' : ''}`} style={{ background: c.swatch || '#777' }}
            aria-label={`${c.name}${c.name === g.color ? ' (selected)' : ''}`} aria-pressed={c.name === g.color} disabled={loading}
            onClick={() => c.name !== g.color && flows.changeResultGarment(p.id, { color: c.name })} />
        ))}
        <span className="spacer" />
        <button className="outfit-item__heart" aria-pressed={liked} aria-label={liked ? `Unlike ${p.name}` : `Like ${p.name}`} onClick={() => flows.toggleLike(p.id)}>
          <Icon name={liked ? 'heartFilled' : 'heart'} size={12} />
        </button>
      </div>
    </div>
  );
}

/** Guest loading: the photo is scanned, exactly as on the website. */
function Scanning({ photo, stage }) {
  return (
    <div className="scan" role="status" aria-live="polite">
      {photo ? <img src={photo} alt="" /> : <div className="scan__placeholder" />}
      <div className="scan__line" aria-hidden="true" />
      <div className="scan__grid" aria-hidden="true" />
      <span className="scan__label">{stage || 'Scanning your photo…'}</span>
    </div>
  );
}

/** Signed-in loading: photo is already there, so show an interactive loading screen with tips. */
function Building({ photo, stale, stage }) {
  const [tip, setTip] = useState(() => Math.floor(Math.random() * TIPS.length));
  useEffect(() => { const t = setInterval(() => setTip(x => (x + 1) % TIPS.length), 2600); return () => clearInterval(t); }, []);
  return (
    <div className="building" role="status" aria-live="polite">
      <img src={stale || photo} alt="" className={stale ? 'is-stale' : ''} />
      {stale && <span className="building__stale">Out of date</span>}
      <div className="building__panel">
        <span className="building__stage">{stage || 'Creating your outfit…'}</span>
        <div className="building__bar"><i /></div>
        <span className="building__tip" key={tip}>{TIPS[tip]}</span>
      </div>
    </div>
  );
}
