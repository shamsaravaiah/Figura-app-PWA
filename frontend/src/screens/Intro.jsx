import { useEffect, useState } from 'react';
import { config } from '../config.js';

/** First launch intro (spec §7). Shown once, dismissible, ~3 s. Reduced motion: no scale. */
export function Intro({ onDone }) {
  const [leaving, setLeaving] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setLeaving(true), config.introMs);
    return () => clearTimeout(t);
  }, []);
  useEffect(() => {
    if (!leaving) return;
    const t = setTimeout(onDone, 500);
    return () => clearTimeout(t);
  }, [leaving, onDone]);
  return (
    <div className={`intro ${leaving ? 'is-leaving' : ''}`} onClick={() => setLeaving(true)} role="dialog" aria-label="Welcome to MyFigura">
      <div className="intro__inner">
        <img className="intro__symbol" src="/assets/figura-symbol.webp" alt="" width="132" height="132" />
        <h1 className="intro__wordmark">MyFigura</h1>
        <p className="intro__sentence">The fashion universe in the palm of your hand</p>
        <span className="intro__divider" aria-hidden="true" />
        <p className="intro__final">Personalised for who you are</p>
      </div>
      <div className="intro__light" aria-hidden="true" />
      <button className="intro__skip" onClick={e => { e.stopPropagation(); setLeaving(true); }}>Skip</button>
    </div>
  );
}
