import { useState } from 'react';
import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { useStore } from '../state/store.jsx';
import { CURRENCIES } from '../lib/currency.js';
import { meApi } from '../api/index.js';

/** Currency (spec §25). Applies everywhere. Display only — checkout stays in the store's currency. */
export default function CurrencySheet({ onClose, closing, isTop }) {
  const { state, patch } = useStore();
  const [sel, setSel] = useState(state.currency);
  const done = () => {
    patch({ currency: sel, currencyConfirmed: true });
    if (state.user) meApi.updateProfile({ currency: sel }).catch(() => {});
    onClose();
  };
  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} title="Currency" footer={<button className="btn btn--light btn--block" onClick={done}>Done</button>}>
      <ul className="list" role="radiogroup" aria-label="Currency">
        {CURRENCIES.map(c => (
          <li key={c.code}>
            <button className="list__row" role="radio" aria-checked={sel === c.code} onClick={() => setSel(c.code)}>
              <span className="list__flag" aria-hidden="true">{c.flag}</span>
              <span className="list__code">{c.code}</span>
              <span className="muted list__name">{c.name}</span>
              {sel === c.code && <Icon name="check" size={16} stroke={2.6} />}
            </button>
          </li>
        ))}
      </ul>
      {!state.rates && <p className="note">Exchange rates are unavailable right now. Prices show in the store’s currency.</p>}
      <p className="note">Prices are converted for display. You pay in the store’s currency at checkout.</p>
    </Sheet>
  );
}
