import { useMemo, useRef, useState } from 'react';
import { Sheet } from '../components/Sheet.jsx';
import { Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { useStore } from '../state/store.jsx';
import { useFlows } from '../state/flows.jsx';
import { useUI } from '../state/ui.jsx';
import { matchesQuery } from '../lib/filters.js';
import { readAndDownscale } from '../lib/image.js';
import { meApi } from '../api/index.js';

/** Add a garment you own: photo upload or pick from catalog. */
export default function WardrobeAddSheet({ onClose, closing, isTop }) {
  const { state, patch } = useStore();
  const flows = useFlows();
  const ui = useUI();
  const cameraInput = useRef(null);
  const libraryInput = useRef(null);
  const [q, setQ] = useState('');
  const [picked, setPicked] = useState(null);
  const [size, setSize] = useState(null);
  const [uploading, setUploading] = useState(false);
  const owned = new Set(state.wardrobe.map(w => w.productId).filter(Boolean));
  const list = useMemo(
    () => [...new Set([...state.added, ...state.feedIds])]
      .map(id => state.products[id])
      .filter(p => p && !owned.has(p.id) && matchesQuery(p, q)),
    [state.added, state.feedIds, state.products, q] // eslint-disable-line react-hooks/exhaustive-deps
  );
  const p = picked && state.products[picked];

  const onPhoto = async e => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    if (!/^image\//.test(f.type) && !/\.heic$/i.test(f.name || '')) {
      ui.toast('That file isn’t a photo. Choose a JPG or PNG.', { tone: 'error' });
      return;
    }
    setUploading(true);
    try {
      const img = await readAndDownscale(f);
      const item = await meApi.uploadWardrobePhoto(img);
      const assetId = item.imageAssetId || item.image_asset_id || null;
      const entry = {
        ...item,
        image: assetId
          ? `/api/media/assets/${assetId}`
          : (item.image && !/[?&]sig=/i.test(item.image) ? item.image : img.dataUrl),
        imageAssetId: assetId,
        source: item.source || 'upload',
        name: item.name || 'Uploaded garment',
      };
      patch({ wardrobe: [entry, ...state.wardrobe.filter(w => w.id !== entry.id)] });
      // Guest cookie may have been minted on upload — refresh identity + server wardrobe.
      try {
        const { authApi } = await import('../api/index.js');
        const user = state.user || await authApi.me();
        const me = await meApi.get().catch(() => null);
        const next = {};
        if (user) next.user = user;
        if (Array.isArray(me?.wardrobe) && me.wardrobe.length) {
          next.wardrobe = me.wardrobe.map(w => {
            const id = w.imageAssetId || w.image_asset_id;
            return id ? { ...w, imageAssetId: id, image: `/api/media/assets/${id}` } : w;
          });
        }
        if (Object.keys(next).length) patch(next);
      } catch { /* local entry already patched */ }
      ui.toast('Photo added to your wardrobe.', { tone: 'success' });
      onClose();
    } catch (err) {
      ui.toast(err?.message || 'Couldn’t upload that photo. Try again.', { tone: 'error' });
    } finally {
      setUploading(false);
    }
  };

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} variant="tall" title={p ? p.name : 'Add garment'}
      footer={p ? (
        <div className="row-gap">
          <button className="btn btn--glass" onClick={() => { setPicked(null); setSize(null); }}>Back</button>
          <button className="btn btn--light" style={{ flex: 1 }} onClick={async () => { await flows.addToWardrobe(p.id, size); onClose(); }}>Add to wardrobe</button>
        </div>
      ) : null}>
      <input ref={cameraInput} type="file" accept="image/*" capture="environment" hidden onChange={onPhoto} />
      <input ref={libraryInput} type="file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif" hidden onChange={onPhoto} />
      {p ? (
        <>
          <div className="row-gap" style={{ gap: 14, marginBottom: 18 }}>
            <div className="builder__thumb" style={{ width: 64, height: 78 }}><Img src={p.images[0]} alt="" /></div>
            <div><span className="card__brand">{p.brand}</span><div style={{ fontWeight: 600 }}>{p.name}</div></div>
          </div>
          <span className="label">Your size</span>
          <div className="chip-row" style={{ marginTop: 10 }} role="radiogroup" aria-label="Your size">
            {p.sizes.map(s => <button key={s.label} role="radio" aria-checked={size === s.label} className={`chip chip--size ${size === s.label ? 'is-selected' : ''}`} onClick={() => setSize(s.label)}>{s.label}</button>)}
          </div>
          <p className="note">Can’t find it? Paste the product link in search to import it first.</p>
        </>
      ) : (
        <>
          <div className="row-gap" style={{ marginBottom: 16, flexWrap: 'wrap' }}>
            <button className="btn btn--light btn--sm" disabled={uploading} onClick={() => cameraInput.current?.click()}>
              <Icon name="camera" size={14} />{uploading ? 'Uploading…' : 'Take photo'}
            </button>
            <button className="btn btn--glass btn--sm" disabled={uploading} onClick={() => libraryInput.current?.click()}>
              Choose from library
            </button>
          </div>
          <p className="muted" style={{ fontSize: 12, marginBottom: 14 }}>Or pick a product you already browsed:</p>
          <div className="search-field search-field--sm" style={{ marginBottom: 14 }}>
            <Icon name="search" size={14} />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search garments you own" aria-label="Search garments" data-autofocus />
          </div>
          <ul className="builder__list">
            {list.map(x => (
              <li key={x.id}>
                <button className="builder__row" style={{ width: '100%' }} onClick={() => setPicked(x.id)}>
                  <div className="builder__thumb"><Img src={x.images[0]} alt="" /></div>
                  <div className="builder__info"><span className="builder__name ellipsis">{x.name}</span><span className="builder__meta">{x.brand}</span></div>
                  <Icon name="chevronRight" size={14} />
                </button>
              </li>
            ))}
            {!list.length && <p className="muted" style={{ textAlign: 'center', padding: 20 }}>No garments found</p>}
          </ul>
        </>
      )}
    </Sheet>
  );
}
