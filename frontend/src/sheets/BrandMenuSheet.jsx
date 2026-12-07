import { useNavigate } from 'react-router-dom';
import { Sheet } from '../components/Sheet.jsx';
import { FiguraSymbol, Icon } from '../components/Icon.jsx';

/** Brand menu (spec §27): About, Connected stores, Privacy & terms. */
export default function BrandMenuSheet({ onClose, closing, isTop }) {
  const navigate = useNavigate();
  const go = to => { onClose(); setTimeout(() => navigate(to), 150); };
  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop}
      head={<div className="sheet__head"><FiguraSymbol size={28} /><h2 className="sheet__title" id="bm-title">Figura</h2><button className="icon-btn icon-btn--30" onClick={onClose} aria-label="Close"><Icon name="close" size={14} /></button></div>}
      labelledBy="bm-title">
      <div className="glass-rows">
        {[['About Figura', '/about', 'info'], ['Connected stores', '/stores', 'bag'], ['Privacy & terms', '/privacy', 'globe']].map(([l, to, ic]) => (
          <button key={to} className="glass-row" onClick={() => go(to)}><Icon name={ic} size={16} /><span>{l}</span><Icon name="chevronRight" size={14} className="muted" /></button>
        ))}
      </div>
    </Sheet>
  );
}
