import { useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { Icon } from '../components/Icon.jsx';
import { PageHeader } from './MyFigura.jsx';
import { CURRENCIES } from '../lib/currency.js';
import { meApi } from '../api/index.js';

const FIELDS = [
  ['height', 'Height', 120, 230], ['chest', 'Chest', 60, 160], ['waist', 'Waist', 50, 160], ['hips', 'Hips', 60, 170],
  ['shoulders', 'Shoulders', 30, 70], ['sleeve', 'Sleeve', 40, 90], ['inseam', 'Inseam', 50, 110], ['neck', 'Neck', 28, 55]
];

/** My profile and measurements (spec §24). Values in cm. */
export default function Profile() {
  const { state, patch } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState({});
  const [saving, setSaving] = useState(false);
  if (!state.user) return <Navigate to="/me" replace />;
  const m = state.measurements;
  const cur = CURRENCIES.find(c => c.code === state.currency);
  const anyEdited = Object.keys(state.measurementsEdited || {}).length > 0;

  const startEdit = () => { setDraft(Object.fromEntries(FIELDS.map(([k]) => [k, m?.[k] ?? '']))); setEdit(true); };
  const errors = Object.fromEntries(FIELDS.map(([k, , lo, hi]) => {
    const v = draft[k];
    if (v === '' || v == null) return [k, null];
    const n = Number(v);
    return [k, !Number.isFinite(n) || n < lo || n > hi ? `${lo}–${hi} cm` : null];
  }));
  const hasErr = Object.values(errors).some(Boolean);
  const save = async () => {
    if (hasErr) return;
    setSaving(true);
    const next = { ...(m || {}) };
    const edited = { ...(state.measurementsEdited || {}) };
    FIELDS.forEach(([k]) => {
      const v = draft[k] === '' ? null : Math.round(Number(draft[k]));
      if (v !== (m?.[k] ?? null)) edited[k] = true;
      next[k] = v;
    });
    try {
      await meApi.updateProfile({ measurements: next });
      patch({ measurements: next, measurementsEdited: edited });
      setEdit(false);
      ui.toast('Measurements saved', { tone: 'success' });
    } catch {
      ui.toast('Couldn’t save. Try again.', { tone: 'error' });
    } finally { setSaving(false); }
  };

  return (
    <div className="me">
      <PageHeader title="My profile" back="/me" />
      <main className="page profile">
        <div className="profile__photo">
          {state.photo ? <img src={state.photo.url} alt="Your full-body photo" /> : <div className="profile__photo-empty"><Icon name="person" size={40} stroke={1.5} /><span>No photo yet</span></div>}
        </div>
        <button className="btn btn--glass btn--block profile__update" onClick={() => ui.open('photo', { mode: 'update' })}>{state.photo ? 'Update photo' : 'Upload photo'}</button>

        <button className="profile-card profile-card--row" onClick={() => ui.open('currency')}>
          <span className="label">Currency</span>
          <span className="spacer" />
          <span aria-hidden="true">{cur?.flag}</span><strong>{state.currency}</strong><Icon name="chevronRight" size={14} />
        </button>

        <section className="profile-card measure">
          <div className="measure__head">
            <span className="label">My measurements</span>
            {anyEdited && !edit && <span className="measure__edited"><i />Edited by you</span>}
            {state.measurementsOutdated && <span className="measure__outdated">Outdated</span>}
          </div>
          {!m && !edit ? (
            <p className="muted" style={{ fontSize: 12.5 }}>Upload a full-body photo and we’ll map your measurements, or enter them by hand.</p>
          ) : (
            <div className="measure__grid">
              {FIELDS.map(([k, label]) => (
                <div key={k} className="measure__cell">
                  {edit ? (
                    <>
                      <input className={`measure__input ${errors[k] ? 'is-error' : ''}`} inputMode="numeric" value={draft[k]} aria-label={`${label} in cm`} aria-invalid={!!errors[k]}
                        onChange={e => setDraft(d => ({ ...d, [k]: e.target.value.replace(/[^0-9.]/g, '').slice(0, 5) }))} />
                      <span className="measure__label">{label} <span className="muted">cm</span></span>
                      {errors[k] && <span className="measure__err">{errors[k]}</span>}
                    </>
                  ) : (
                    <>
                      <span className="measure__value">{m?.[k] ?? '—'}{state.measurementsEdited?.[k] && <i className="measure__dot" aria-label="edited" />}</span>
                      <span className="measure__label">{label}</span>
                    </>
                  )}
                </div>
              ))}
            </div>
          )}
          {edit ? (
            <div className="row-gap" style={{ marginTop: 16, justifyContent: 'flex-end' }}>
              <button className="btn btn--glass btn--sm" onClick={() => setEdit(false)}>Cancel</button>
              <button className="btn btn--light btn--sm" onClick={save} disabled={hasErr || saving}>{saving ? 'Saving…' : 'Save'}</button>
            </div>
          ) : (
            <div className="measure__foot">
              <p>Measured you slightly off, or your body changed? You can edit any value by hand.</p>
              <button className="btn btn--glass btn--sm" onClick={startEdit}>Adjust manually</button>
            </div>
          )}
          <p className="note">{anyEdited ? 'Values marked with a dot were edited by you; the rest are estimated from your photo.' : 'Estimated from your photo, in centimetres.'}</p>
        </section>

        <section className="profile-card">
          <span className="label">Account</span>
          <div className="glass-rows" style={{ marginTop: 10 }}>
            <button className="glass-row" onClick={flows.signOut}><Icon name="arrowRight" size={15} /><span>Sign out</span></button>
            {state.photo && (
              <button className="glass-row" onClick={() => ui.open('confirm', {
                title: 'Delete your photo?', body: 'Your photo and the measurements from it will be deleted. Saved outfits stay.', confirm: 'Delete photo', danger: true,
                onConfirm: async () => { await meApi.deletePhoto(); patch({ photo: null, measurements: null, measurementsEdited: {} }); ui.toast('Photo deleted'); }
              })}><Icon name="trash" size={15} /><span>Delete photo</span></button>
            )}
            <button className="glass-row glass-row--danger" onClick={() => ui.open('confirm', {
              title: 'Delete your account?', body: 'This permanently deletes your account, photo, measurements, saved outfits, likes and wardrobe. This can’t be undone.', confirm: 'Delete account', danger: true,
              onConfirm: flows.deleteAccount
            })}><Icon name="trash" size={15} /><span>Delete account</span></button>
          </div>
        </section>
      </main>
    </div>
  );
}
