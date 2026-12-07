import { useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { usePrice } from '../components/Price.jsx';
import { catalogApi } from '../api/index.js';
import { lockScroll } from '../components/Sheet.jsx';

/** Product detail (spec §6 / §12). Opens over the grid; closing returns to the same spot. */
export default function ProductDetail() {
  const { id } = useParams();
  const { state, addProducts } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const navigate = useNavigate();
  const location = useLocation();
  const p = state.products[id];
  const [status, setStatus] = useState(p ? 'ready' : 'loading');
  const [color, setColor] = useState(null);
  const [size, setSize] = useState(null);
  const [idx, setIdx] = useState(0);
  const [infoOpen, setInfoOpen] = useState(false);
  const galleryRef = useRef(null);
  const rootRef = useRef(null);

  useEffect(() => {
    if (p) { setStatus('ready'); return; }
    let alive = true;
    catalogApi.get(id).then(x => { if (alive) { addProducts([x]); setStatus('ready'); } }).catch(() => alive && setStatus('error'));
    return () => { alive = false; };
  }, [id, p, addProducts]);

  useEffect(() => { setColor(null); setSize(null); setIdx(0); rootRef.current?.scrollTo(0, 0); }, [id]);
  useEffect(() => {
    const unlock = lockScroll();
    rootRef.current?.focus({ preventScroll: true });
    return unlock;
  }, []);

  const close = () => (location.state?.background ? navigate(-1) : navigate('/', { replace: true }));
  useEffect(() => {
    const onKey = e => { if (e.key === 'Escape' && !ui.sheets.some(s => !s.closing)) close(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  const price = usePrice(p?.price);
  if (status === 'loading') return <div className="detail" ref={rootRef} tabIndex={-1}><div className="page-fallback"><div className="spinner" /></div></div>;
  if (status === 'error' || !p) {
    return (
      <div className="detail" ref={rootRef} tabIndex={-1}>
        <div className="detail__top"><button className="icon-btn icon-btn--34" onClick={close} aria-label="Close"><Icon name="close" size={14} /></button></div>
        <div className="empty"><h3>This product isn’t available</h3><p>It may have been removed by the store.</p><button className="btn btn--light btn--md" onClick={close}>Back</button></div>
      </div>
    );
  }

  const selColor = p.colors.find(c => c.name === color) || p.colors[0];
  const hasVariantImages = !!selColor?.images?.length;
  const images = hasVariantImages ? selColor.images : p.images;
  const onScroll = () => {
    const el = galleryRef.current;
    if (el) setIdx(Math.round(el.scrollLeft / el.clientWidth));
  };
  const goTo = i => {
    const el = galleryRef.current;
    if (el) el.scrollTo({ left: i * el.clientWidth, behavior: 'smooth' });
    setIdx(i);
  };
  const hasInfo = p.description || p.materials || p.care;

  return (
    <div className="detail" ref={rootRef} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="pd-title">
      <div className="detail__top">
        <button className="icon-btn icon-btn--34 detail__close" onClick={close} aria-label="Close"><Icon name="close" size={14} /></button>
      </div>
      <div className="detail__layout">
        <div className="detail__media">
          <div className="gallery">
            <div className="gallery__track" ref={galleryRef} onScroll={onScroll}>
              {images.map((src, i) => (
                <button key={src + i} className="gallery__slide" onClick={() => ui.open('zoom', { images: images.map(u => ({ url: u })), index: i })} aria-label={`Zoom image ${i + 1}`}>
                  <Img src={src} alt={`${p.brand} ${p.name}${images.length > 1 ? `, image ${i + 1} of ${images.length}` : ''}`} eager={i === 0} />
                </button>
              ))}
            </div>
            {images.length > 1 && <span className="gallery__counter" aria-hidden="true">{idx + 1} / {images.length}</span>}
          </div>
          {images.length > 1 && (
            <div className="gallery__thumbs" role="tablist" aria-label="Images">
              {images.map((src, i) => (
                <button key={src + i} role="tab" aria-selected={idx === i} className={`gallery__thumb ${idx === i ? 'is-on' : ''}`} onClick={() => goTo(i)} aria-label={`Image ${i + 1}`}>
                  <Img src={src} alt="" />
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="detail__info">
          <div className="detail__eyebrow"><strong>{p.brand}</strong><span className="dot" aria-hidden="true">·</span><span>Sold by {p.store}</span></div>
          <div className="detail__title-row">
            <h1 id="pd-title" className="detail__title">{p.name}</h1>
            <a className="detail__visit" href={p.url} target="_blank" rel="noopener noreferrer"><Icon name="external" size={13} />Visit store</a>
          </div>
          <div className="detail__price">
            <span>{price.main || 'Price at store'}</span>
            {price.converted && <span className="detail__orig">{price.original}</span>}
          </div>

          {p.colors.length > 0 && (
            <section className="detail__section">
              <span className="label">Color · {selColor.name}</span>
              <div className="chip-row" role="radiogroup" aria-label="Colour">
                {p.colors.map(c => (
                  <button key={c.name} role="radio" aria-checked={c.name === selColor.name} className={`chip ${c.name === selColor.name ? 'is-selected' : ''}`}
                    onClick={() => { setColor(c.name); goTo(0); }}>
                    <span className="chip__dot" style={{ background: c.swatch || '#777' }} />{c.name}
                  </button>
                ))}
              </div>
              {!hasVariantImages && <p className="note">The store has no images for {selColor.name}, so the default images are shown.</p>}
            </section>
          )}

          {p.sizes.length > 0 && (
            <section className="detail__section">
              <div className="group__head" style={{ marginBottom: 0 }}>
                <span className="label">Size{size ? ` · ${size}` : ''}</span>
                {p.sizeGuideUrl && <a className="btn btn--glass btn--sm" style={{ height: 28 }} href={p.sizeGuideUrl} target="_blank" rel="noopener noreferrer">Size guide <Icon name="external" size={11} /></a>}
              </div>
              <div className="chip-row" role="radiogroup" aria-label="Size">
                {p.sizes.map(s => (
                  <button key={s.label} role="radio" aria-checked={size === s.label} disabled={s.stock === 'out_of_stock'}
                    className={`chip chip--size ${size === s.label ? 'is-selected' : ''}`} onClick={() => setSize(size === s.label ? null : s.label)}>
                    {s.label}
                  </button>
                ))}
              </div>
              <p className="note">Sizes as listed by the store. Stock isn’t confirmed — check on the store’s page before buying.</p>
            </section>
          )}

          {hasInfo && (
            <div className="accordion detail__accordion">
              <button className="accordion__head" aria-expanded={infoOpen} onClick={() => setInfoOpen(o => !o)}>
                <span>Product description &amp; info</span><Icon name={infoOpen ? 'chevronUp' : 'chevronDown'} size={14} />
              </button>
              {infoOpen && (
                <div className="accordion__body">
                  {p.description && <div><span className="label">Description</span><p>{p.description}</p></div>}
                  {p.materials && <div><span className="label">Materials</span><p>{p.materials}</p></div>}
                  {p.care && <div><span className="label">Care</span><p>{p.care}</p></div>}
                </div>
              )}
            </div>
          )}
          {state.user && (
            <button className="link-btn" style={{ marginTop: 18 }} onClick={() => flows.addToWardrobe(p.id, size)}>I own this — add to wardrobe</button>
          )}
        </div>
      </div>
      <div className="detail__footer">
        <button className="btn btn--cta btn--block detail__tryon" onClick={() => flows.tryOn([{ productId: p.id, color: selColor.name, size }])}>Try on</button>
      </div>
    </div>
  );
}
