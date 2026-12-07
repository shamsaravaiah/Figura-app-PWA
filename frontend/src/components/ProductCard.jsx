import { memo } from 'react';
import { Icon } from './Icon.jsx';
import { Img } from './Img.jsx';
import { usePrice } from './Price.jsx';

/** Feed product card (spec §5). */
export const ProductCard = memo(function ProductCard({ product, liked, onOpen, onLike, onTryOn, eager }) {
  const price = usePrice(product.price);
  const img = product.colors?.[0]?.images?.[0] || product.images?.[0];
  return (
    <article className="card">
      <div className="card__tile" onClick={() => onOpen(product)} role="presentation">
        <button className="card__heart" aria-pressed={!!liked} aria-label={liked ? `Unlike ${product.name}` : `Like ${product.name}`}
          onClick={e => { e.stopPropagation(); onLike(product); }}>
          <Icon name={liked ? 'heartFilled' : 'heart'} size={12} stroke={2.2} />
        </button>
        <a className="card__store" href={product.url} target="_blank" rel="noopener noreferrer" aria-label={`Visit ${product.store} (opens in a new tab)`}
          onClick={e => e.stopPropagation()}>
          <Icon name="external" size={13} stroke={2} />
        </a>
        <button className="card__open sr-only" onClick={() => onOpen(product)}>Open {product.name}</button>
        <Img src={img} alt={`${product.brand} ${product.name}`} className="card__img" eager={eager} />
        {product.imported && (
          <span className="card__badge"><Icon name="link" size={10} /> <span className="ellipsis">{product.storeDomain || product.store}</span></span>
        )}
      </div>
      <div className="card__brand ellipsis">{product.brand}</div>
      <div className="card__line">
        <span className="card__name" title={product.name}>{product.name}</span>
        <span className={`card__price ${price.main ? '' : 'card__price--none'}`}>{price.main || 'Price at store'}</span>
      </div>
      <button className="btn btn--tryon" onClick={() => onTryOn(product)}>Try on</button>
    </article>
  );
});

export function CardSkeleton() {
  return (
    <div className="card" aria-hidden="true">
      <div className="card__tile skeleton" style={{ background: undefined }} />
      <div className="skeleton" style={{ height: 9, width: '45%', marginBottom: 6 }} />
      <div className="skeleton" style={{ height: 12, width: '85%' }} />
      <div className="skeleton" style={{ height: 34, borderRadius: 17, marginTop: 9 }} />
    </div>
  );
}
