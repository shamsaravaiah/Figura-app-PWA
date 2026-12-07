import { useUI } from '../state/ui.jsx';
import { Icon } from './Icon.jsx';

export function Toasts() {
  const { toasts, dismissToast } = useUI();
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map(t => (
        <div key={t.id} className={`toast toast--${t.tone}`}>
          {t.tone === 'success' && <Icon name="check" size={16} />}
          <span>{t.message}</span>
          {t.action && <button onClick={() => { t.action.onClick(); dismissToast(t.id); }}>{t.action.label}</button>}
        </div>
      ))}
    </div>
  );
}
