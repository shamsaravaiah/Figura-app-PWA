import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { useStore } from '../state/store.jsx';
import { useFlows } from '../state/flows.jsx';
import { convert, formatMoney, priceView } from '../lib/currency.js';

/** Shop this outfit (spec §21). Not a unified checkout — each store opens separately. */
export default function ShopSheet({ onClose, closing, isTop, outfit }) {
  const { state } = useStore();
  const flows = useFlows();
  const src = outfit || state.result;
  const garments = (src?.garments || []).map(g => ({ ...g, product: state.products[g.productId], size: src.sizes?.[g.productId]?.chosen || g.size, rec: src.sizes?.[g.productId]?.recommended })).filter(g => g.product);
  const owned = new Set(state.wardrobe.map(w => w.productId));
  const cur = state.currency;

  const total = (() => {
    const buy = garments.filter(g => !owned.has(g.productId));
    const vals = buy.map(g => convert(g.product.price, cur, state.rates));
    const known = vals.filter(v => v != null);
    return { buy: buy.length, known: known.length, sum: known.reduce((a, b) => a + b, 0), converted: buy.some(g => g.product.price?.currency !== cur) };
  })();

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} backdrop="nested" title="Shop this outfit"
      footer={
        <>
          <div className="shop__total">
            {total.buy === 0 ? <span>All items are in your wardrobe</span> : total.known < total.buy ? (
              <><span>Subtotal · {total.known} of {total.buy} items</span><strong>{total.known ? formatMoney(total.sum, cur) : '—'}</strong></>
            ) : (
              <><span>Total</span><strong>{total.converted ? '≈ ' : ''}{formatMoney(total.sum, cur)}</strong></>
            )}
          </div>
          <p className="note" style={{ marginTop: 6, marginBottom: 12 }}>Final price and availability at the store. Shipping and other charges may apply.</p>
          <button className="btn btn--light btn--block" onClick={onClose}>Done</button>
        </>
      }>
      <p className="shop__intro">Your selected color and size are shown. Each store opens separately.</p>
      <div className="shop__list">
        {garments.map(g => {
          const pv = priceView(g.product.price, cur, state.rates);
          const isOwned = owned.has(g.productId);
          return (
            <div key={g.productId} className="shop-card">
              <div className="shop-card__row">
                <div className="shop-card__thumb"><Img src={(g.product.colors.find(c => c.name === g.color)?.images || g.product.images)[0]} alt="" /></div>
                <div className="shop-card__info">
                  <span className="card__brand">{g.product.brand}</span>
                  <span className="shop-card__name">{g.product.name}</span>
                  <span className="muted" style={{ fontSize: 11.5 }}>{[g.color, g.size && `Size ${g.size}`].filter(Boolean).join(' · ')}</span>
                </div>
                <div className="shop-card__price">
                  {isOwned ? <span className="owned">Already owned</span> : <strong>{pv.main || 'Price at store'}</strong>}
                  {!isOwned && pv.converted && <span className="muted" style={{ fontSize: 10.5 }}>{pv.original}</span>}
                  <span className="muted" style={{ fontSize: 11 }}>{g.product.store}</span>
                </div>
              </div>
              {g.rec && <p className="shop-card__rec">Regular fit · {g.rec} recommended</p>}
              <div className="chip-row" role="group" aria-label="Size">
                {g.product.sizes.map(s => (
                  <button key={s.label} className={`chip chip--size ${s.label === g.size ? 'is-selected chip--success' : ''}`} aria-pressed={s.label === g.size}
                    disabled={s.stock === 'out_of_stock' || !!outfit}
                    onClick={() => !outfit && flows.changeResultGarment(g.productId, { size: s.label })}>
                    {s.label}{s.label === g.size && <Icon name="check" size={10} stroke={3} />}
                  </button>
                ))}
              </div>
              {g.size && g.rec && g.size !== g.rec && <p className="fit__warn" style={{ marginTop: 8 }}>{g.size} isn’t your recommended size ({g.rec}).</p>}
              {!isOwned && (
                <a className="btn btn--blue btn--block" style={{ marginTop: 12 }} href={g.product.url} target="_blank" rel="noopener noreferrer">
                  Visit store <Icon name="external" size={13} />
                </a>
              )}
            </div>
          );
        })}
      </div>
    </Sheet>
  );
}
