import { useEffect, useId, useRef } from 'react';
import { Icon } from './Icon.jsx';

let locks = 0;
export function lockScroll() {
  locks++;
  document.body.classList.add('scroll-locked');
  return () => { locks--; if (locks <= 0) { locks = 0; document.body.classList.remove('scroll-locked'); } };
}

const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]),textarea:not([disabled]),select:not([disabled]),[tabindex]:not([tabindex="-1"])';

/**
 * Bottom sheet on phones, centred dialog on ≥768px.
 * Escape + backdrop close, focus trap, focus restore, drag-down on the handle.
 */
export function Sheet({
  onClose, closing, variant = 'default', backdrop = 'default', title, titleId, head, children, footer,
  footerFade = false, showHandle = true, showClose = true, closeSize = 30, isTop = true, className = '', bodyRef, labelledBy, dismissible = true
}) {
  const ref = useRef(null);
  const autoId = useId();
  const tid = titleId || labelledBy || autoId + '-t';

  useEffect(() => lockScroll(), []);

  useEffect(() => {
    const prev = document.activeElement;
    const el = ref.current;
    const first = el?.querySelector('[data-autofocus]') || el?.querySelector(FOCUSABLE);
    requestAnimationFrame(() => (first || el)?.focus({ preventScroll: true }));
    return () => { if (prev && prev.focus) prev.focus({ preventScroll: true }); };
  }, []);

  useEffect(() => {
    if (!isTop) return;
    const onKey = e => {
      if (e.key === 'Escape' && dismissible) { e.stopPropagation(); onClose?.(); }
      if (e.key === 'Tab' && ref.current) {
        const f = [...ref.current.querySelectorAll(FOCUSABLE)].filter(x => x.offsetParent !== null);
        if (!f.length) return;
        const a = f[0], b = f[f.length - 1];
        if (e.shiftKey && document.activeElement === a) { e.preventDefault(); b.focus(); }
        else if (!e.shiftKey && document.activeElement === b) { e.preventDefault(); a.focus(); }
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [isTop, onClose, dismissible]);

  // drag-to-dismiss from the handle / header
  const drag = useRef(null);
  const onPointerDown = e => {
    if (!dismissible || window.matchMedia('(min-width: 768px)').matches) return;
    if (e.target.closest('button, a, input, textarea, select, [role="button"]')) return; // never steal clicks
    drag.current = { y: e.clientY, dy: 0, id: e.pointerId, captured: false, el: e.currentTarget };
  };
  const onPointerMove = e => {
    if (!drag.current || !ref.current) return;
    drag.current.dy = Math.max(0, e.clientY - drag.current.y);
    if (!drag.current.captured && drag.current.dy > 6) { drag.current.captured = true; drag.current.el.setPointerCapture?.(drag.current.id); }
    if (!drag.current.captured) return;
    ref.current.style.transform = `translateY(${drag.current.dy}px)`;
    ref.current.style.transition = 'none';
  };
  const onPointerUp = () => {
    if (!drag.current || !ref.current) return;
    const { dy, captured } = drag.current;
    drag.current = null;
    if (!captured) return;
    ref.current.style.transition = 'transform .25s var(--ease-out)';
    if (dy > 110) onClose?.();
    else ref.current.style.transform = '';
  };

  const variantClass = { default: '', filter: 'sheet--filter', result: 'sheet--result', auth: 'sheet--auth', tall: 'sheet--tall', full: 'sheet--full' }[variant] || '';
  const bdClass = { default: '', result: 'backdrop--result', nested: 'backdrop--nested' }[backdrop] || '';

  return (
    <div className={`overlay ${closing ? 'is-closing' : ''}`} style={{ pointerEvents: isTop && !closing ? 'auto' : 'none' }}>
      <div className={`backdrop ${bdClass}`} onClick={dismissible ? onClose : undefined} aria-hidden="true" />
      <section
        ref={ref}
        className={`sheet ${variantClass} ${className}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title || labelledBy ? tid : undefined}
        tabIndex={-1}
        inert={!isTop ? '' : undefined}
      >
        <div onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp} style={{ touchAction: 'none' }}>
          {showHandle && <div className="sheet__handle" aria-hidden="true" />}
          {head !== undefined ? head : (title || showClose) && (
            <div className="sheet__head">
              {title && <h2 className="sheet__title" id={tid}>{title}</h2>}
              {!title && <span className="spacer" />}
              {showClose && dismissible && (
                <button className={`icon-btn icon-btn--${closeSize}`} onClick={onClose} aria-label="Close">
                  <Icon name="close" size={14} />
                </button>
              )}
            </div>
          )}
        </div>
        <div className="sheet__body" ref={bodyRef}>{children}</div>
        {footer && <div className={`sheet__foot ${footerFade ? 'sheet__foot--fade' : ''}`}>{footer}</div>}
      </section>
    </div>
  );
}

export function Dialog({ onClose, closing, children, labelledBy, isTop = true }) {
  const ref = useRef(null);
  useEffect(() => lockScroll(), []);
  useEffect(() => {
    const el = ref.current?.querySelector('[data-autofocus]') || ref.current?.querySelector(FOCUSABLE);
    requestAnimationFrame(() => el?.focus());
    if (!isTop) return;
    const onKey = e => { if (e.key === 'Escape') onClose?.(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose, isTop]);
  return (
    <div className={`overlay overlay--center ${closing ? 'is-closing' : ''}`}>
      <div className="backdrop" onClick={onClose} aria-hidden="true" />
      <div ref={ref} className="dialog" role="dialog" aria-modal="true" aria-labelledby={labelledBy}>{children}</div>
    </div>
  );
}
