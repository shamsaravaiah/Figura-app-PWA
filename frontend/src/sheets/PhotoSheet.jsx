import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Sheet } from '../components/Sheet.jsx';
import { FiguraSymbol, Icon } from '../components/Icon.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { readAndDownscale } from '../lib/image.js';
import { photoApi } from '../api/index.js';

const NOT_MEASURED = 'We couldn’t measure it just now. Try uploading it again soon.';

/**
 * Personal photo upload (spec §13). Same sheet from Try on (path B) and Create account (path A).
 * mode: 'tryon' → Show my results · 'account' → Create account · 'update' → Use this photo
 */
export default function PhotoSheet({ onClose, closing, isTop, mode = 'tryon', garments }) {
  const { state, patch } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const cameraInput = useRef(null);
  const libraryInput = useRef(null);
  const [phase, setPhase] = useState(mode !== 'update' && state.photo ? 'accepted' : 'idle'); // idle|uploading|accepted|rejected
  const [preview, setPreview] = useState(mode !== 'update' ? state.photo?.url : null);
  const [reason, setReason] = useState(null);
  const [measured, setMeasured] = useState(true);

  const pickCamera = () => cameraInput.current?.click();
  const pickLibrary = () => libraryInput.current?.click();
  const onFile = async e => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    if (!/^image\//.test(f.type)) { setPhase('rejected'); setReason('That file isn’t a photo. Choose a JPG, PNG or HEIC image.'); return; }
    setPhase('uploading'); setReason(null);
    try {
      const img = await readAndDownscale(f);
      setPreview(img.dataUrl);
      const r = await photoApi.upload(img);
      if (r.status === 'accepted') {
        const ok = r.measured !== false;
        patch(ok
          ? { photo: { id: r.photoId, url: r.url || img.dataUrl }, measurements: r.measurements || state.measurements, measurementsEdited: {}, measurementsOutdated: false }
          : { photo: { id: r.photoId, url: r.url || img.dataUrl } });
        setMeasured(ok);
        setPhase('accepted');
      } else {
        setPhase('rejected'); setReason(r.reason || 'We couldn’t use this photo.');
      }
    } catch (err) {
      setPhase('rejected');
      setReason(err?.message === 'unreadable' ? 'We couldn’t open this photo. Try another one.' : 'Upload failed. Check your connection and try again.');
    }
  };

  const proceed = () => {
    if (mode === 'tryon') { onClose(); setTimeout(() => flows.tryOn(garments || []), 200); }
    else if (mode === 'account') { onClose(); setTimeout(() => ui.open('signIn', { pending: { type: 'account-created' }, reason: 'account' }), 200); }
    else if (measured) { onClose(); ui.toast('Photo updated. Your measurements were refreshed.', { tone: 'success' }); }
    else { onClose(); ui.toast(NOT_MEASURED); }
  };
  const cta = mode === 'tryon' ? 'Show my results' : mode === 'account' ? (state.user ? 'Continue' : 'Create account') : 'Use this photo';

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} variant="tall" closeSize={30}
      head={
        <div className="sheet__head photo__head">
          <div className="photo__brand">
            <div className="auth__brand"><FiguraSymbol size={18} /><span>Figura</span></div>
            <span className="muted" style={{ fontSize: 11 }}>Upload once. Use everywhere.</span>
          </div>
          <button className="icon-btn icon-btn--30" onClick={onClose} aria-label="Close"><Icon name="close" size={14} /></button>
        </div>
      }
      footer={phase === 'accepted' ? <button className="btn btn--light btn--block" onClick={proceed} data-autofocus>{cta}</button> : null}
    >
      <input ref={cameraInput} type="file" accept="image/*" capture="environment" hidden onChange={onFile} />
      <input ref={libraryInput} type="file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif" hidden onChange={onFile} />
      {phase === 'accepted' ? (
        <>
          <h2 className="photo__title">{measured ? 'Perfect — that works.' : 'Photo saved'}</h2>
          <p className="photo__sub">{measured ? 'We’ll map your measurements from this photo. You can retake it anytime.' : NOT_MEASURED}</p>
          <div className="photo__accepted">
            <span className="photo__ok" aria-label="Photo accepted"><Icon name="check" size={12} stroke={3} /></span>
            <img src={preview} alt="Your photo" />
            <div className="photo__retake-row">
              <button className="btn btn--glass btn--sm photo__retake" onClick={pickCamera}><Icon name="camera" size={13} />Retake</button>
              <button className="btn btn--glass btn--sm photo__retake photo__retake--lib" onClick={pickLibrary}>Library</button>
            </div>
          </div>
        </>
      ) : (
        <>
          <h2 className="photo__title">Upload one photo. We do the rest.</h2>
          <div className={`upload ${phase}`}>
            {phase === 'uploading' && preview ? (
              <div className="upload__progress">
                <img src={preview} alt="" />
                <div className="upload__veil"><div className="spinner" /><span>Uploading your photo…</span></div>
              </div>
            ) : phase === 'rejected' ? (
              <div className="upload__failed">
                {preview && <img src={preview} alt="The photo you chose" />}
                <div className="upload__reason" role="alert">
                  <Icon name="info" size={16} />
                  <span>{reason}</span>
                </div>
                <div className="upload__actions row-gap">
                  <button className="btn btn--light btn--md" onClick={pickCamera}><Icon name="camera" size={14} />Take photo</button>
                  <button className="btn btn--glass btn--md" onClick={pickLibrary}>Choose from library</button>
                </div>
              </div>
            ) : (
              <div className="upload__empty" style={{ cursor: 'default' }}>
                <span className="upload__body"><Icon name="person" size={38} stroke={1.6} /></span>
                <span className="upload__hint">Full body, head to toe</span>
                <div className="row-gap" style={{ marginTop: 12, justifyContent: 'center', flexWrap: 'wrap' }}>
                  <button className="btn btn--light btn--sm" onClick={pickCamera}><Icon name="camera" size={14} />Take photo</button>
                  <button className="btn btn--glass btn--sm" onClick={pickLibrary}>Choose from library</button>
                </div>
              </div>
            )}
          </div>
          <ul className="upload__tips">
            <li><Icon name="check" size={11} stroke={2.6} />Full body</li>
            <li><Icon name="check" size={11} stroke={2.6} />Just you</li>
            <li><Icon name="check" size={11} stroke={2.6} />Good light</li>
          </ul>
          <p className="upload__privacy">Processed securely. <Link to="/privacy" onClick={onClose}>Privacy</Link></p>
        </>
      )}
    </Sheet>
  );
}
