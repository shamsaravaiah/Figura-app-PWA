import { useState } from 'react';
import { PageHeader } from './MyFigura.jsx';
import { useUI } from '../state/ui.jsx';
import { meApi } from '../api/index.js';
import { config } from '../config.js';

const CONNECTED = []; // real retailer integrations only — none are live yet

/** Information pages (spec §27). */
export default function InfoPage({ page }) {
  if (page === 'stores') return <Stores />;
  if (page === 'privacy') return <Privacy />;
  return (
    <div className="me">
      <PageHeader title="About Figura" back="/" />
      <main className="page prose">
        <p>Figura lets you try on clothes from any store on your own body. Upload one full-body photo and we map your measurements, so every garment shows how it looks and which size fits you.</p>
        <h2>How it works</h2>
        <p>Browse Discover or paste a link from any online store. Tap Try on to see the garment on you, check How it fits for your size, and Shop this outfit to buy from each store directly.</p>
        <h2>Your Figura ID</h2>
        <p>Your Figura ID is your photo, measurements and fit preferences. It stays private to you and is used only to create your try-ons and size recommendations. You can edit your measurements or delete your photo at any time in My profile.</p>
        <h2>Contact</h2>
        <p><a href={`mailto:${config.supportEmail}`}>{config.supportEmail}</a></p>
      </main>
    </div>
  );
}

function Stores() {
  const ui = useUI();
  const [store, setStore] = useState('');
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const send = async e => {
    e.preventDefault();
    if (!store.trim()) return;
    setBusy(true);
    try { await meApi.requestStore({ store: store.trim() }); setSent(true); setStore(''); }
    catch { ui.toast('Couldn’t send. Try again.', { tone: 'error' }); }
    finally { setBusy(false); }
  };
  return (
    <div className="me">
      <PageHeader title="Connected stores" back="/" />
      <main className="page prose">
        {CONNECTED.length ? (
          <ul>{CONNECTED.map(s => <li key={s}>{s}</li>)}</ul>
        ) : (
          <p>No stores are connected yet. You can still bring in products from most online stores by pasting a product link into search.</p>
        )}
        <h2>Request a store</h2>
        <form onSubmit={send} className="row-gap" style={{ alignItems: 'stretch' }}>
          <input className="text-input" value={store} onChange={e => setStore(e.target.value)} placeholder="Store name or website" aria-label="Store name or website" />
          <button className="btn btn--light" disabled={busy || !store.trim()}>Send</button>
        </form>
        {sent && <p role="status" style={{ color: 'var(--success)' }}>Thanks — we’ve got your request.</p>}
      </main>
    </div>
  );
}

function Privacy() {
  return (
    <div className="me">
      <PageHeader title="Privacy & terms" back="/" />
      <main className="page prose">
        <p className="muted">Summary for MyFigura users in Sweden (EU/GDPR) and India (DPDP Act 2023). The full legal text is provided by Figura Labs.</p>
        <h2>What we store</h2>
        <p>Your sign-in identity (Apple or Google), your full-body photo, the measurements estimated from it and any you edit, your fit preference, liked garments, imported products, saved outfits and wardrobe.</p>
        <h2>How your photo is used</h2>
        <p>Your photo is used only to create your try-on images and estimate your measurements. It is never sent to the Figura Stylist language model and is never shared with stores. We never ask for unclothed photos.</p>
        <h2>Where it is stored</h2>
        <p>Data is stored encrypted in Microsoft Azure data centres in the EU (Sweden) for European users and in India for Indian users.</p>
        <h2>Your rights</h2>
        <p>You can view and edit your data in My profile, delete your photo, or delete your whole account at any time. Deleting your account removes all your data.</p>
        <h2>Stores and prices</h2>
        <p>Figura is not a store. Prices and stock are shown as listed by the store and converted for display. Final price and availability are at the store. Shipping and other charges may apply.</p>
      </main>
    </div>
  );
}
