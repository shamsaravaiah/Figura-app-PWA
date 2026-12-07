import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Sheet } from '../components/Sheet.jsx';
import { AppleLogo, FiguraSymbol, GoogleLogo, Icon } from '../components/Icon.jsx';
import { useFlows } from '../state/flows.jsx';
import { session } from '../lib/storage.js';
import { config } from '../config.js';
import { authApi } from '../api/index.js';

/** Account and sign-in (spec §14). Cancel keeps selection and result. */
export default function SignInSheet({ onClose, closing, isTop, pending }) {
  const flows = useFlows();
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const gisReady = Boolean(config.googleClientId);

  const go = async provider => {
    if (provider === 'apple') {
      setError('Apple Sign-In is coming soon.');
      return;
    }
    setBusy(provider); setError(null);
    try {
      if (provider === 'google' && gisReady) {
        if (pending) session.set('figura:pending-action', pending);
        const user = await authApi.signInWithGoogle();
        await flows.finishSignIn(user, pending);
        return;
      }
      await flows.signIn(provider, pending);
    } catch (err) {
      // Account may already exist / cookie may have been set even if the UI raced to an error.
      try {
        const existing = await authApi.me();
        if (existing) {
          await flows.finishSignIn(existing, pending);
          return;
        }
      } catch { /* fall through to error */ }
      const msg = err?.message || 'Sign-in didn’t go through. Try again, or choose another option.';
      setError(msg);
      setBusy(null);
    }
  };
  const notNow = () => { session.remove('figura:pending-action'); onClose(); };
  return (
    <Sheet onClose={notNow} closing={closing} isTop={isTop} variant="auth" showClose={false} head={null} labelledBy="auth-title">
      <div className="auth">
        <div className="auth__brand"><FiguraSymbol size={20} /><span>Figura</span></div>
        <h2 id="auth-title" className="auth__title">Save your profile in seconds</h2>
        <p className="auth__body">Try your next find with a profile that remembers you — your photo, your fit, your style.</p>
        <div className="auth__buttons">
          <button className="auth-btn auth-btn--apple" onClick={() => go('apple')} disabled={!!busy} data-autofocus>
            {busy === 'apple' ? <span className="spinner spinner--dark" /> : <AppleLogo />}
            <span>Continue with Apple</span><Icon name="chevronRight" size={14} className="auth-btn__chev" />
          </button>
          <button className="auth-btn auth-btn--google" onClick={() => go('google')} disabled={!!busy}>
            {busy === 'google' ? <span className="spinner spinner--dark" style={{ width: 16, height: 16, borderWidth: 2 }} /> : <GoogleLogo />}
            <span>Continue with Google</span><Icon name="chevronRight" size={14} className="auth-btn__chev" />
          </button>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="btn btn--ghost auth__notnow" onClick={notNow}>Not now</button>
        <p className="auth__legal">Your data is private and secure. <Link to="/privacy" onClick={onClose}>Privacy</Link></p>
      </div>
    </Sheet>
  );
}
