import { useNavigate } from 'react-router-dom';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { FiguraSymbol, Icon } from './Icon.jsx';
import { Avatar } from './Avatar.jsx';

/** Feed header: brand menu, shared search, assistant, profile. */
export function Header() {
  const navigate = useNavigate();
  const ui = useUI();
  const flows = useFlows();
  return (
    <div className="header__row">
      <button className="brand-btn" aria-label="Figura menu" onClick={() => ui.open('brandMenu')}>
        <FiguraSymbol size={34} />
      </button>
      <button className="search-field search-field--btn" onClick={() => navigate('/search')} aria-label="Search items or paste link">
        <Icon name="search" size={15} />
        <span className="ellipsis">Search items or paste link</span>
      </button>
      <button className="icon-btn" aria-label="Ask Figura stylist" onClick={() => flows.openStylist(null)}>
        <Icon name="chat" size={16} />
      </button>
      <button className="brand-btn" aria-label="My profile" onClick={() => navigate('/me')} style={{ width: 36 }}>
        <Avatar />
      </button>
    </div>
  );
}
