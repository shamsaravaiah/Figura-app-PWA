import { useStore } from '../state/store.jsx';
import { priceView } from '../lib/currency.js';

export function usePrice(price) {
  const { state } = useStore();
  return priceView(price, state.currency, state.rates);
}

/** Inline price. Unknown price shows "Price at store" — never zero. */
export function Price({ price, className = '', showOriginal = false }) {
  const v = usePrice(price);
  if (!v.main) return <span className={`${className} price--none`}>Price at store</span>;
  return (
    <span className={className}>
      <span>{v.main}</span>
      {showOriginal && v.converted && <span className="price__orig">{v.original}</span>}
    </span>
  );
}
