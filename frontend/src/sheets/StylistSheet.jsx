import { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { Sheet } from '../components/Sheet.jsx';
import { FiguraSymbol, Icon } from '../components/Icon.jsx';
import { Img } from '../components/Img.jsx';
import { useStore } from '../state/store.jsx';
import { useUI } from '../state/ui.jsx';
import { useFlows } from '../state/flows.jsx';
import { stylistApi } from '../api/index.js';
import { priceView, toBase } from '../lib/currency.js';

const SUGGESTIONS = ['Style something I own', 'Help me choose between items', 'Find an outfit for an occasion'];
const threads = new Map(); // keep conversations while the app is open

function formatChatHtml(text) {
  const raw = String(text || '');
  const escaped = raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
  return escaped
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/\n/g, '<br/>');
}

/**
 * Figura Stylist (spec §11). Same assistant, two modes:
 * general (feed header) and context (from a result: knows the garment on this person).
 * The body photo is never sent to the language model.
 */
export default function StylistSheet({ onClose, closing, isTop, context }) {
  const { state } = useStore();
  const ui = useUI();
  const flows = useFlows();
  const location = useLocation();
  const mode = context ? 'context' : 'general';
  const product = context ? state.products[context.productIds[0]] : null;
  const threadKey = context ? 'ctx:' + context.productIds.join(',') : 'general';
  const cached = threads.get(threadKey);
  const [msgs, setMsgs] = useState(() => (cached?.msgs || []));
  const [conversationId, setConversationId] = useState(() => cached?.conversationId || null);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(null);
  const bodyRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => { threads.set(threadKey, { msgs, conversationId }); }, [msgs, conversationId, threadKey]);
  useEffect(() => { const el = bodyRef.current; if (el) requestAnimationFrame(() => { el.scrollTop = el.scrollHeight; }); }, [msgs, busy]);

  const send = async raw => {
    const t = (raw ?? text).trim();
    if (!t || busy) return;
    const next = [...msgs, { role: 'user', text: t }];
    setMsgs(next); setText(''); setBusy(true); setFailed(null);
    try {
      const color = context?.colors?.[product?.id];
      const r = await stylistApi.send({
        mode, messages: next,
        context: {
          ...(context || {}),
          product,
          color,
          conversationId
        },
        state: {
          products: Object.values(state.products),
          measurements: state.measurements,
          fitPref: state.fitPref || 'regular',
          user: state.user ? { name: state.user.name || null } : null,
          liked: Object.keys(state.liked || {})
            .sort((a, b) => (state.liked[b] || 0) - (state.liked[a] || 0))
            .slice(0, 20)
            .map(id => {
              const p = state.products[id];
              return {
                id,
                name: p?.name || null,
                brand: p?.brand || null,
                category: p?.category || null,
              };
            }),
          outfits: (state.outfits || []).slice(0, 8).map(o => ({
            id: o.id,
            name: o.name || null,
            garments: (o.garments || []).slice(0, 6).map(g => ({
              productId: g.productId,
              name: state.products[g.productId]?.name || null,
              brand: state.products[g.productId]?.brand || null,
            })),
          })),
          wardrobe: state.wardrobe.map(w => ({
            id: w.id,
            productId: w.productId || null,
            name: w.name || state.products[w.productId]?.name || 'Uploaded garment',
            brand: w.brand || state.products[w.productId]?.brand || null,
            image: w.image || state.products[w.productId]?.images?.[0] || null,
            imageAssetId: w.imageAssetId || w.image_asset_id || null,
            category: w.category || state.products[w.productId]?.category || null,
            source: w.source || (w.productId ? 'catalog' : 'upload'),
          })),
        }
      });
      if (r.conversationId) setConversationId(r.conversationId);
      let products = (r.products || []).filter(Boolean);
      if (r.maxPrice) products = products.filter(p => { const v = toBase(p.price, state.rates); return v != null && v <= r.maxPrice; });
      setMsgs(m => [...m, { role: 'assistant', text: r.text, products }]);
    } catch {
      setMsgs(msgs); setText(t); setFailed('Message didn’t send. Your text is kept — tap send to retry.');
    } finally {
      setBusy(false);
      inputRef.current?.focus({ preventScroll: true });
    }
  };

  const head = context ? (
    <div className="sheet__head chat__head">
      <span className="chat__ctx-icon"><Icon name="chat" size={16} /></span>
      <div className="chat__title">
        <h2 id="chat-title">Ask about the {product?.role === 'outerwear' ? 'jacket' : product?.category.toLowerCase().replace(/s$/, '') || 'outfit'}</h2>
        <span className="muted ellipsis">{[product?.name, context.colors?.[product?.id]].filter(Boolean).join(' · ')}</span>
      </div>
      <button className="icon-btn icon-btn--30" onClick={onClose} aria-label="Close"><Icon name="close" size={14} /></button>
    </div>
  ) : (
    <div className="sheet__head chat__head">
      <FiguraSymbol size={28} />
      <div className="chat__title">
        <h2 id="chat-title">Figura stylist</h2>
        <span className="muted">Hey{state.user?.name ? ` ${state.user.name.split(' ')[0]}` : ''}, how can I help you today?</span>
      </div>
      <button className="icon-btn icon-btn--30" onClick={onClose} aria-label="Close"><Icon name="close" size={14} /></button>
    </div>
  );

  return (
    <Sheet onClose={onClose} closing={closing} isTop={isTop} variant="tall" backdrop={context ? 'nested' : 'default'} head={head} labelledBy="chat-title" bodyRef={bodyRef} className="chat"
      footer={
        <>
          {failed && <p className="form-error" role="alert" style={{ marginTop: 0 }}>{failed}</p>}
          <form className="chat__composer" onSubmit={e => { e.preventDefault(); send(); }}>
            <input ref={inputRef} className="text-input" value={text} onChange={e => setText(e.target.value)} placeholder="Ask about fit, size, style…" aria-label="Message" enterKeyHint="send" />
            {context ? (
              <button type="submit" className="chat__send-icon" aria-label="Send" disabled={!text.trim() || busy}><Icon name="send" size={16} stroke={2.4} /></button>
            ) : (
              <button type="submit" className="btn btn--light btn--md" disabled={!text.trim() || busy}>Send</button>
            )}
          </form>
        </>
      }>
      <div className="chat__log" aria-live="polite">
        {!msgs.length && !context && (
          <div className="chat__suggestions">
            {SUGGESTIONS.map(s => <button key={s} className="chip" onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
        {!msgs.length && context && (
          <div className="chat__suggestions">
            {['Should I take M?', 'Which trousers suit it?', 'Will it fit over a thick sweater?', 'Show me something similar in navy'].map(s => <button key={s} className="chip" onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`msg msg--${m.role}`}>
            <div className="msg__bubble" dangerouslySetInnerHTML={{ __html: formatChatHtml(m.text) }} />
            {m.products?.length > 0 && (
              <div className="msg__products">
                {m.products.map(p => {
                  const pv = priceView(p.price, state.currency, state.rates);
                  const owned = p.owned || String(p.id || '').startsWith('closet:');
                  return (
                    <div key={p.id} className="msg__product">
                      <button
                        className="msg__product-img"
                        onClick={() => {
                          if (owned) return;
                          ui.closeAll();
                          setTimeout(() => flows.openProduct(p.id, location), 250);
                        }}
                        aria-label={owned ? p.name : `Open ${p.name}`}
                      >
                        <Img src={p.images?.[0]} alt="" />
                      </button>
                      <span className="card__brand ellipsis">{p.brand}</span>
                      <div className="card__line"><span className="card__name" style={{ fontSize: 12 }}>{p.name}</span></div>
                      <span className="card__price">{owned ? 'In your wardrobe' : (pv.main || 'Price at store')}</span>
                      {!owned && (
                        <button className="btn btn--tryon btn--sm btn--block" style={{ marginTop: 6 }}
                          onClick={() => { onClose(); setTimeout(() => flows.tryOn([{ productId: p.id }]), 220); }}>Try on</button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        ))}
        {busy && <div className="msg msg--assistant"><div className="msg__bubble typing" aria-label="Stylist is typing"><i /><i /><i /></div></div>}
      </div>
    </Sheet>
  );
}
