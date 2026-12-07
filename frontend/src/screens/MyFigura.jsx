import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useFlows } from '../state/flows.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { Avatar } from '../components/Avatar.jsx';
import { CURRENCIES } from '../lib/currency.js';
import { startAccount } from './Feed.jsx';

export function PageHeader({ title, back = -1, right }) {
  const navigate = useNavigate();
  return (
    <header className="page-header">
      <button className="page-header__back" onClick={() => (typeof back === 'number' && window.history.length > 1 ? navigate(back) : navigate(typeof back === 'string' ? back : '/'))} aria-label="Back">
        <Icon name="chevronLeft" size={18} />
      </button>
      <h1 className="page-header__title">{title}</h1>
      <span className="spacer" />
      {right}
    </header>
  );
}

export function CurrencyPill() {
  const { state } = useStore();
  const ui = useUI();
  const c = CURRENCIES.find(x => x.code === state.currency);
  return <button className="pill" onClick={() => ui.open('currency')} aria-label={`Currency: ${state.currency}. Change`}><span aria-hidden="true">{c?.flag}</span>{state.currency}</button>;
}

/** MyFigura overview (spec §22). Order: profile row, Saved outfits, Liked, Added, Wardrobe. */
export default function MyFigura() {
  const { state, loadFeed } = useStore();
  const ui = useUI();
  const navigate = useNavigate();
  const flows = useFlows();
  const location = useLocation();
  const open = id => flows.openProduct(id, location);
  useEffect(() => { if (state.feedStatus === 'idle') loadFeed(); }, [state.feedStatus, loadFeed]);

  if (!state.user && !(state.wardrobe || []).length) {
    return (
      <div className="me">
        <PageHeader title="My profile" back="/" />
        <main className="page">
          <div className="empty" style={{ paddingTop: '22vh' }}>
            <img src="/assets/figura-symbol.webp" alt="" width="44" height="44" />
            <h3>My profile</h3>
            <p>Discover pieces that suit your style, find your size and try them on — without uploading your photo again.</p>
            <button className="btn btn--light btn--md" onClick={() => startAccount(ui, state)}>Create account</button>
            <button className="link-btn" onClick={() => ui.open('signIn', {})}>I already have an account</button>
          </div>
        </main>
      </div>
    );
  }

  const liked = Object.keys(state.liked).sort((a, b) => state.liked[b] - state.liked[a]).map(id => state.products[id]).filter(Boolean);
  const added = state.added.map(id => state.products[id]).filter(Boolean);
  const wardrobe = state.wardrobe.map(w => {
    const product = w.productId ? state.products[w.productId] : null;
    const name = w.name || product?.name || 'Uploaded garment';
    const image = w.image || product?.images?.[0] || null;
    return { ...w, product, name, image };
  }).filter(w => w.product || w.image || w.source === 'upload');

  return (
    <div className="me">
      <PageHeader title="MyFigura" back="/" right={<CurrencyPill />} />
      <main className="page me__page">
        <button className="profile-row" onClick={() => navigate('/me/profile')}>
          <Avatar size={52} />
          <span className="profile-row__text">
            <span className="profile-row__title">My profile</span>
            <span className="muted">Measurements · Fit · Style</span>
          </span>
          <Icon name="chevronRight" size={16} />
        </button>

        <Section title="Saved outfits" to="/me/saved" count={state.outfits.length} empty="Your outfits will appear here" emptyAction={null}>
          <div className="hscroll">
            {state.outfits.map(o => (
              <button key={o.id} className="thumb thumb--outfit" onClick={() => ui.open('savedOutfit', { outfitId: o.id })} aria-label={`Open outfit ${o.name}`}>
                <Img src={o.image} alt="" />
              </button>
            ))}
          </div>
        </Section>

        <Section title="Liked garments" to="/me/liked" count={liked.length} empty="Save pieces you like" emptyAction={['Browse Discover', () => navigate('/?tab=discover')]}>
          <div className="hscroll">
            {liked.map(p => (
              <button key={p.id} className="thumb thumb--liked" onClick={() => open(p.id)} aria-label={p.name}><Img src={p.images[0]} alt="" /></button>
            ))}
          </div>
        </Section>

        <Section title="Added products" to="/me/added" count={added.length} empty="Bring a product into Figura" emptyAction={['Paste a link', () => navigate('/search')]}>
          <div className="five">
            {added.slice(0, 4).map(p => <button key={p.id} className="thumb thumb--small" onClick={() => open(p.id)} aria-label={p.name}><Img src={p.images[0]} alt="" /></button>)}
            <button className="thumb thumb--small thumb--add" onClick={() => navigate('/search')}><Icon name="plus" size={14} /><span>Add product</span></button>
          </div>
        </Section>

        <Section title="Your wardrobe" to="/me/wardrobe" count={wardrobe.length} empty="Start with something you own" emptyAction={['Add garment', () => ui.open('wardrobeAdd')]}>
          <div className="five">
            {wardrobe.slice(0, 4).map(w => (
              <button
                key={w.id}
                className="thumb thumb--small"
                onClick={() => (w.productId ? open(w.productId) : navigate('/me/wardrobe'))}
                aria-label={`${w.name}${w.size ? `, size ${w.size}` : ''}`}
              >
                <Img src={w.image} alt="" />
              </button>
            ))}
            <button className="thumb thumb--small thumb--add" onClick={() => ui.open('wardrobeAdd')}><Icon name="plus" size={14} /><span>Add garment</span></button>
          </div>
        </Section>
      </main>
    </div>
  );
}

function Section({ title, to, count, empty, emptyAction, children }) {
  const navigate = useNavigate();
  return (
    <section className="me__section">
      <div className="me__section-head">
        <h2>{title}</h2>
        {count > 0 && <button className="link-btn" onClick={() => navigate(to)}>View all</button>}
      </div>
      {count > 0 ? children : (
        <div className="me__empty">
          <span>{empty}</span>
          {emptyAction && <button className="link-btn" onClick={emptyAction[1]}>{emptyAction[0]}</button>}
        </div>
      )}
    </section>
  );
}
