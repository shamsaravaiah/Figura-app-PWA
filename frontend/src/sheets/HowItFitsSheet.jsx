import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { fitApi } from '../api/index.js';

const PREFS = [['slim', 'Slim'], ['regular', 'Regular'], ['relaxed', 'Relaxed']];

/** How it fits (spec §19) — nested sheet. No invented measurements, no fixed "M". */
export default function HowItFitsSheet({ onClose, closing, isTop, productId }) {
  const { state, patch, setResult } = useStore();
  const ui = useUI();
  const navigate = useNavigate();
  const p = state.products[productId];
  const r = state.result;
  const [pref, setPref] = useState(state.fitPref || 'regular');
  const [prefOpen, setPrefOpen] = useState(false);
  const [fit, setFit] = useState(null);
  const [err, setErr] = useState(false);
  const chosenInit = r?.sizes?.[productId]?.chosen || null;
  const [chosen, setChosen] = useState(chosenInit);

  useEffect(() => {
    let alive = true;
    setFit(null); setErr(false);
    if (!state.measurements) { setFit({ recommended: null }); return; }
    fitApi.get({ product: p, measurements: state.measurements, preference: pref })
      .then(f => { if (alive) { setFit(f); setChosen(c => c || f.recommended); } })
      .catch(() => alive && setErr(true));
    return () => { alive = false; };
  }, [p, pref, state.measurements]);

  if (!p) return null;
  const apply = () => {
    patch({ fitPref: pref });
    if (r?.garments?.some(g => g.productId === productId)) {
      setResult({ sizes: { ...r.sizes, [productId]: { ...r.sizes?.[productId], chosen, recommended: fit?.recommended ?? r.sizes?.[productId]?.recommended } } });
    }
    onClose();
  };
  const mismatch = chosen && fit?.recommended && chosen !== fit.recommended;

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} backdrop="nested" title={p.name} className="fit-sheet"
      footer={<button className="btn btn--light btn--block" onClick={apply} disabled={!chosen}>{chosen ? `Use size ${chosen}` : 'Choose a size'}</button>}>
      <div className="chip-row fit__sizes" role="radiogroup" aria-label="Size">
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
      </div>

      <div className="accordion fit__pref">
        <button className="accordion__head" aria-expanded={prefOpen} onClick={() => setPrefOpen(o => !o)}>
          <span>Want a slim or relaxed fit?</span><Icon name={prefOpen ? 'chevronUp' : 'chevronDown'} size={14} />
        </button>
        {prefOpen && (
          <div className="accordion__body">
            <div className="chip-row" role="radiogroup" aria-label="Fit preference">
              {PREFS.map(([k, l]) => <button key={k} role="radio" aria-checked={pref === k} className={`chip ${pref === k ? 'is-selected' : ''}`} onClick={() => setPref(k)}>{l}</button>)}
            </div>
          </div>
        )}
      </div>

      <div className="fit__result" aria-live="polite">
        {err ? (
          <p className="muted">We couldn’t get a size recommendation right now. <button className="link-btn" onClick={() => setPref(x => x)}>Try again</button></p>
        ) : !fit ? (
          <div className="row-gap"><span className="spinner" style={{ width: 16, height: 16, borderWidth: 2 }} /><span className="muted">Finding your size…</span></div>
        ) : !fit.recommended ? (
          <>
            <p className="fit__headline fit__headline--plain">No size recommendation yet</p>
            <p className="fit__detail">{state.photo ? 'We need your measurements for this. Add them in My profile.' : 'Upload a photo so we can map your measurements.'}</p>
            {!state.photo && <button className="btn btn--glass btn--sm" onClick={() => ui.open('photo', { mode: 'update' })}>Upload photo</button>}
          </>
        ) : (
          <>
            <p className="fit__headline"><Icon name="check" size={14} stroke={3} />{fit.headline}</p>
            <p className="fit__detail">{fit.detail}</p>
            {fit.uncertainty && <p className="fit__warn"><Icon name="info" size={12} />{fit.uncertainty}</p>}
            {mismatch && <p className="fit__warn">Size {chosen} isn’t your recommended size — it may fit {p.sizes.findIndex(s => s.label === chosen) > p.sizes.findIndex(s => s.label === fit.recommended) ? 'looser' : 'tighter'}.</p>}
            <button className="link-btn fit__measure" onClick={() => { ui.closeAll(); navigate('/me/profile'); }}>See measurements <Icon name="chevronRight" size={11} /></button>
          </>
        )}
      </div>
      <p className="note">Sizes as listed by the store. Stock isn’t confirmed — check on the store’s page before buying.</p>
    </Sheet>
  );
}
