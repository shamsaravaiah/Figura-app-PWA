import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { fitApi } from '../api/index.js';

/** Why /fit has no size (issue #5): what the shopper reads, and whether a new photo fixes it. */
const NO_SIZE = {
  no_body: { title: 'Let’s find your size', detail: 'Add one full-body photo and we’ll do the rest.', upload: true },
  no_body_photo: { title: 'Almost there', detail: 'We haven’t measured your photo yet. Upload it again to get your size.', upload: true },
  photo_expired: { title: 'Time for a fresh photo', detail: 'Upload a new one and we’ll size you again.', upload: true },
  no_chart: { title: 'No size chart', detail: 'We don’t have a size chart for this one. The store’s size guide can help.', store: true },
  unavailable: { title: 'We can’t size this right now', detail: 'Give it a minute, then try again.', retry: true },
  not_clothing: { title: 'No size needed', detail: 'This one doesn’t come in sizes.' },
};

/** How it fits (spec §19) — nested sheet. No invented measurements, no fixed "M". */
export default function HowItFitsSheet({ onClose, closing, isTop, productId }) {
  const { state, setResult } = useStore();
  const ui = useUI();
  const navigate = useNavigate();
  const p = state.products[productId];
  const r = state.result;
  const [fit, setFit] = useState(null);
  const [err, setErr] = useState(false);
  const chosenInit = r?.sizes?.[productId]?.chosen || null;
  const [chosen, setChosen] = useState(chosenInit);

  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let alive = true;
    setFit(null); setErr(false);
    // Always ask: the backend knows why there is no size (no photo, no chart, not clothing…).
    fitApi.get({ product: p, measurements: state.measurements, preference: state.fitPref || 'regular' })
      .then(f => { if (alive) { setFit(f); setChosen(c => c || f.recommended); } })
      .catch(() => alive && setErr(true));
    return () => { alive = false; };
  }, [p, state.fitPref, state.measurements, attempt]);

  if (!p) return null;
  const apply = () => {
    if (r?.garments?.some(g => g.productId === productId)) {
      setResult({ sizes: { ...r.sizes, [productId]: { ...r.sizes?.[productId], chosen, recommended: fit?.recommended ?? r.sizes?.[productId]?.recommended } } });
    }
    onClose();
  };
  const mismatch = chosen && fit?.recommended && chosen !== fit.recommended;
  const noSizes = fit?.reason === 'not_clothing';
  const why = fit && !fit.recommended
    ? NO_SIZE[fit.reason === 'no_body' && state.photo ? 'no_body_photo' : fit.reason] || NO_SIZE.unavailable
    : null;

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} backdrop="nested" title={p.name} className="fit-sheet"
      footer={noSizes ? null : <button className="btn btn--light btn--block" onClick={apply} disabled={!chosen}>{chosen ? `Use size ${chosen}` : 'Choose a size'}</button>}>
      {!noSizes && <div className="chip-row fit__sizes" role="radiogroup" aria-label="Size">
        {p.sizes.map(s => {
          const isRec = s.label === fit?.recommended;
          return (
            <button key={s.label} role="radio" aria-checked={chosen === s.label}
              className={`chip chip--size ${isRec ? 'chip--success' : ''} ${chosen === s.label ? 'is-selected' : ''}`}
              disabled={s.stock === 'out_of_stock'} onClick={() => setChosen(s.label)}>
              {s.label}{isRec && <Icon name="check" size={11} stroke={3} />}
            </button>
          );
        })}
      </div>}

      <div className="fit__result" aria-live="polite">
        {err ? (
          <p className="muted">We can’t size this right now. Give it a minute, then <button className="link-btn" onClick={() => setAttempt(a => a + 1)}>try again</button>.</p>
        ) : !fit ? (
          <div className="row-gap"><span className="spinner" style={{ width: 16, height: 16, borderWidth: 2 }} /><span className="muted">Finding your size…</span></div>
        ) : why ? (
          <>
            <p className="fit__headline fit__headline--plain">{why.title}</p>
            <p className="fit__detail">{why.detail}</p>
            {why.upload && <button className="btn btn--glass btn--sm" onClick={() => ui.open('photo', { mode: 'update' })}>Upload photo</button>}
            {why.retry && <button className="link-btn" onClick={() => setAttempt(a => a + 1)}>Try again</button>}
            {why.store && p.url && <a className="link-btn" href={p.url} target="_blank" rel="noopener noreferrer">Open the store’s size guide</a>}
          </>
        ) : (
          <>
            <p className="fit__headline"><Icon name="check" size={14} stroke={3} />{fit.headline}</p>
            <p className="fit__detail">{fit.detail}</p>
            {fit.caution && <p className="fit__warn"><Icon name="info" size={12} />{fit.caution}</p>}
            {mismatch && <p className="fit__warn">Size {chosen} isn’t your recommended size — it may fit {p.sizes.findIndex(s => s.label === chosen) > p.sizes.findIndex(s => s.label === fit.recommended) ? 'looser' : 'tighter'}.</p>}
            <button className="link-btn fit__measure" onClick={() => { ui.closeAll(); navigate('/me/profile'); }}>See measurements <Icon name="chevronRight" size={11} /></button>
          </>
        )}
      </div>
      {!noSizes && <p className="note">Sizes as listed by the store. Stock isn’t confirmed — check on the store’s page before buying.</p>}
    </Sheet>
  );
}
