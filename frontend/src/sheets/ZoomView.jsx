import { useEffect, useRef, useState } from 'react';
import { Icon } from '../components/Icon.jsx';
import { lockScroll } from '../components/Sheet.jsx';

/** Full-screen imagery (spec §18). Natural aspect ratio, never crops. Buttons as well as gestures. */
export default function ZoomView({ onClose, closing, isTop, images, index = 0 }) {
  const [i, setI] = useState(index);
  const [scale, setScale] = useState(1);
  const touch = useRef(null);
  useEffect(() => {
    const unlock = lockScroll();
    const onKey = e => {
      if (!isTop) return;
      if (e.key === 'Escape') onClose();
      if (e.key === 'ArrowRight') setI(x => (x + 1) % images.length);
      if (e.key === 'ArrowLeft') setI(x => (x - 1 + images.length) % images.length);
    };
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); unlock(); };
  }, [images.length, onClose, isTop]);
  useEffect(() => setScale(1), [i]);
  const img = images[i];
  return (
    <div className={`zoom ${closing ? 'is-closing' : ''}`} role="dialog" aria-modal="true" aria-label="Image viewer"
      onTouchStart={e => { touch.current = e.touches[0].clientX; }}
      onTouchEnd={e => {
        if (touch.current == null || scale > 1 || images.length < 2) return;
        const dx = e.changedTouches[0].clientX - touch.current;
        if (Math.abs(dx) > 50) setI(x => (x + (dx < 0 ? 1 : -1) + images.length) % images.length);
        touch.current = null;
      }}>
      <p className="zoom__tip">{images.length > 1 ? 'Swipe or use the arrow to switch view · double-tap to zoom' : 'Double-tap to zoom'}</p>
      <img src={img.url || img} alt={img.view ? `${img.view} view` : ''} style={{ transform: `scale(${scale})` }} onDoubleClick={() => setScale(s => (s > 1 ? 1 : 2))} />
      {img.view && <span className="zoom__label">{img.view}</span>}
      <button className="zoom__close" onClick={onClose} aria-label="Close" autoFocus><Icon name="close" size={16} /></button>
      {images.length > 1 && (
        <button className="zoom__next" onClick={() => setI(x => (x + 1) % images.length)} aria-label="Next image"><Icon name="chevronRight" size={20} /></button>
      )}
    </div>
  );
}
