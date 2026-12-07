import { useState } from 'react';
import { Dialog } from '../components/Sheet.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { defaultOutfitName, useFlows } from '../state/flows.jsx';

/** Save outfit (spec §10 / §20). Cancel never discards. Saving / saved / failed + retry. */
export default function SaveDialog({ onClose, closing, isTop }) {
  const { state } = useStore();
  const flows = useFlows();
  const ui = useUI();
  const r = state.result;
  const isUpdate = !!r?.savedOutfitId;
  const [name, setName] = useState(isUpdate ? r.savedName || '' : '');
  const [mode, setMode] = useState(isUpdate ? 'update' : 'new');
  const [status, setStatus] = useState('idle');
  const [error, setError] = useState(null);

  const save = async e => {
    e?.preventDefault();
    setStatus('saving');
    setError(null);
    try {
      await flows.saveOutfit(name, mode);
      onClose();
      ui.toast('Outfit saved to MyFigura', { tone: 'success' });
    } catch (err) {
      setStatus('failed');
      setError(err?.message || 'Saving failed. Your outfit and name are kept — try again.');
    }
  };
  return (
    <Dialog onClose={onClose} closing={closing} isTop={isTop} labelledBy="save-title">
      <form onSubmit={save}>
        <h2 id="save-title">Name your outfit</h2>
        <p>What do you want to call it?</p>
        <input className="text-input" value={name} onChange={e => setName(e.target.value)} placeholder={`e.g. Night out`} maxLength={60} data-autofocus aria-label="Outfit name" />
        <p className="note">{name.trim() ? '' : `Leave empty to use “${defaultOutfitName(state.outfits)}”.`}</p>
        {isUpdate && (
          <div className="chip-row" role="radiogroup" style={{ marginTop: 12 }}>
            <button type="button" role="radio" aria-checked={mode === 'update'} className={`chip ${mode === 'update' ? 'is-selected' : ''}`} onClick={() => setMode('update')}>Update outfit</button>
            <button type="button" role="radio" aria-checked={mode === 'new'} className={`chip ${mode === 'new' ? 'is-selected' : ''}`} onClick={() => setMode('new')}>Save as new</button>
          </div>
        )}
        {status === 'failed' && <p className="form-error" role="alert">{error || 'Saving failed. Your outfit and name are kept — try again.'}</p>}
        <div className="dialog__actions">
          <button type="button" className="btn btn--glass" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn--light" disabled={status === 'saving'}>
            {status === 'saving' ? <><span className="spinner spinner--dark" />Saving</> : status === 'failed' ? 'Retry' : 'Save'}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
