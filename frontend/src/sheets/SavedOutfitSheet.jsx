import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { convert, formatMoney, priceView } from '../lib/currency.js';

/** A saved outfit (spec §9, 33): the result, each garment with size, colour and Visit store, and the total. */
export default function SavedOutfitSheet({ onClose, closing, isTop, outfitId }) {
  const { state, patch, setResult } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const o = state.outfits.find(x => x.id === outfitId);
  if (!o) return null;
  const items = o.garments.map(g => ({ ...g, product: state.products[g.productId] })).filter(g => g.product);
  const owned = new Set(state.wardrobe.map(w => w.productId));
  const buy = items.filter(g => !owned.has(g.productId));
  const vals = buy.map(g => convert(g.product.price, state.currency, state.rates)).filter(v => v != null);
  const partial = vals.length < buy.length;

  const reopen = () => {
    setResult({ garments: o.garments, status: 'ready', images: o.images || [{ view: 'Front', url: o.image }], sizes: Object.fromEntries(o.garments.map(g => [g.productId, { chosen: g.size }])), saved: true, savedOutfitId: o.id, savedName: o.name, guestScan: false, sample: false });
    onClose();
    setTimeout(() => ui.open('result'), 200);
  };
  const remove = () => ui.open('confirm', {
    title: 'Delete this outfit?', body: `“${o.name}” will be removed from Saved outfits.`, confirm: 'Delete', danger: true,
    onConfirm: () => { patch({ outfits: state.outfits.filter(x => x.id !== o.id) }); onClose(); ui.toast('Outfit deleted'); }
  });

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} variant="tall" title={o.name}
      footer={
        <div className="shop__total">
          {buy.length === 0 ? <span>All items are in your wardrobe</span> : partial
            ? <><span>Subtotal · {vals.length} of {buy.length} items</span><strong>{formatMoney(vals.reduce((a, b) => a + b, 0), state.currency)}</strong></>
            : <><span>Total</span><strong>{formatMoney(vals.reduce((a, b) => a + b, 0), state.currency)}</strong></>}
        </div>
      }>
      <button className="saved__image" onClick={reopen} aria-label="Open this outfit">
        <Img src={o.image} alt={`Saved outfit ${o.name}`} fit="contain" />
      </button>
      <div className="saved__items">
        {items.map(g => {
          const pv = priceView(g.product.price, state.currency, state.rates);
          return (
            <div key={g.productId} className="shop-card saved__item">
              <div className="shop-card__row">
                <div className="shop-card__info">
                  <span className="shop-card__name">{g.product.name}</span>
                  <span className="muted" style={{ fontSize: 11.5 }}>{owned.has(g.productId) ? 'Already owned' : pv.main || 'Price at store'} · {g.product.store}</span>
                  <div className="row-gap" style={{ marginTop: 6 }}>
                    {g.color && <span className="mini-chip"><span className="chip__dot" style={{ background: g.product.colors.find(c => c.name === g.color)?.swatch }} />{g.color}</span>}
                    {g.size && <span className="mini-chip mini-chip--success">Your size {g.size}</span>}
                  </div>
                </div>
                <a className="btn btn--blue btn--sm" href={g.product.url} target="_blank" rel="noopener noreferrer">Visit store <Icon name="external" size={12} /></a>
              </div>
            </div>
          );
        })}
      </div>
      <div className="row-gap" style={{ justifyContent: 'center', marginTop: 16 }}>
        <button className="btn btn--glass btn--sm" onClick={reopen}><Icon name="rotate" size={13} />Open result</button>
        <button className="btn btn--glass btn--sm" onClick={() => { onClose(); setTimeout(() => flows.tryOn(o.garments), 220); }}>Try on again</button>
        <button className="btn btn--ghost btn--sm btn--danger" onClick={remove}><Icon name="trash" size={13} />Delete</button>
      </div>
    </Sheet>
  );
}
