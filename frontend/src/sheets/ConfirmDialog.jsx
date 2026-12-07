import { useState } from 'react';
import { Dialog } from '../components/Sheet.jsx';

export default function ConfirmDialog({ onClose, closing, isTop, title, body, confirm = 'Confirm', danger, onConfirm }) {
  const [busy, setBusy] = useState(false);
  return (
    <Dialog onClose={onClose} closing={closing} isTop={isTop} labelledBy="confirm-title">
      <h2 id="confirm-title">{title}</h2>
      <p>{body}</p>
      <div className="dialog__actions">
        <button className="btn btn--glass" onClick={onClose} data-autofocus>Cancel</button>
        <button className={`btn ${danger ? 'btn--danger-solid' : 'btn--light'}`} disabled={busy}
          onClick={async () => { setBusy(true); try { await onConfirm?.(); } finally { onClose(); } }}>{busy ? <span className="spinner" /> : confirm}</button>
      </div>
    </Dialog>
  );
}
