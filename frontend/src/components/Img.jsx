import { useEffect, useState } from 'react';
import { Icon } from './Icon.jsx';

/** Image with loading + missing states; never stretches (object-fit: contain by default). */
export function Img({ src, alt = '', className = 'tile-img', fit = 'contain', eager = false, style, onLoad }) {
  const [state, setState] = useState(src ? 'loading' : 'missing');
  // Re-try when the URL changes (e.g. expired SAS → stable /api/media/assets/… proxy).
  useEffect(() => {
    setState(src ? 'loading' : 'missing');
  }, [src]);
  if (!src || state === 'missing') {
    return (
      <div className="img-missing" role="img" aria-label={alt || 'Image unavailable'}>
        <Icon name="shirt" size={26} stroke={1.5} />
      </div>
    );
  }
  return (
    <>
      {state === 'loading' && <div className="img-loading skeleton" aria-hidden="true" />}
      <img
        key={src}
        src={src} alt={alt} className={className} loading={eager ? 'eager' : 'lazy'} decoding="async"
        data-loaded={state === 'loaded'} style={{ objectFit: fit, ...style }}
        onLoad={e => { setState('loaded'); onLoad?.(e); }} onError={() => setState('missing')}
      />
    </>
  );
}
