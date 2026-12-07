import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';

const UICtx = createContext(null);
let seq = 0;

/**
 * Overlay stack (design system §29): page → result / sheet → nested sheet → zoom.
 * Only the top layer is interactive; closing a nested sheet returns to its parent.
 */
export function UIProvider({ children }) {
  const [sheets, setSheets] = useState([]);
  const [toasts, setToasts] = useState([]);
  const sheetsRef = useRef(sheets);
  sheetsRef.current = sheets;

  const open = useCallback((type, props = {}) => {
    const key = `${type}-${++seq}`;
    setSheets(s => [...s, { key, type, props, closing: false }]);
    return key;
  }, []);

  const close = useCallback(key => {
    setSheets(s => s.map(x => (x.key === key ? { ...x, closing: true } : x)));
    setTimeout(() => setSheets(s => s.filter(x => x.key !== key)), 280);
  }, []);

  const closeType = useCallback(type => {
    sheetsRef.current.filter(x => x.type === type && !x.closing).forEach(x => close(x.key));
  }, [close]);

  const closeAll = useCallback(() => {
    setSheets(s => s.map(x => ({ ...x, closing: true })));
    setTimeout(() => setSheets([]), 280);
  }, []);

  const update = useCallback((key, props) => {
    setSheets(s => s.map(x => (x.key === key ? { ...x, props: { ...x.props, ...props } } : x)));
  }, []);

  const isOpen = useCallback(type => sheetsRef.current.some(x => x.type === type && !x.closing), []);

  const toast = useCallback((message, opts = {}) => {
    const id = ++seq;
    setToasts(() => [{ id, message, tone: opts.tone || 'default', action: opts.action }]);
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), opts.duration || 3400);
  }, []);
  const dismissToast = useCallback(id => setToasts(t => t.filter(x => x.id !== id)), []);

  const value = useMemo(() => ({ sheets, open, close, closeType, closeAll, update, isOpen, toasts, toast, dismissToast }),
    [sheets, open, close, closeType, closeAll, update, isOpen, toasts, toast, dismissToast]);
  return <UICtx.Provider value={value}>{children}</UICtx.Provider>;
}

export function useUI() {
  const c = useContext(UICtx);
  if (!c) throw new Error('useUI outside UIProvider');
  return c;
}
