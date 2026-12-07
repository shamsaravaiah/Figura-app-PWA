import { lazy, Suspense, useEffect, useState } from 'react';
import { Route, Routes, useLocation } from 'react-router-dom';
import { StoreProvider, useStore } from './state/store.jsx';
import { UIProvider } from './state/ui.jsx';
import { FlowProvider } from './state/flows.jsx';
import { SheetHost } from './sheets/SheetHost.jsx';
import { Toasts } from './components/Toasts.jsx';
import { ErrorBoundary } from './components/ErrorBoundary.jsx';
import { Intro } from './screens/Intro.jsx';
import Feed from './screens/Feed.jsx';
import { config } from './config.js';
import { Icon } from './components/Icon.jsx';

const Search = lazy(() => import('./screens/Search.jsx'));
const ProductDetail = lazy(() => import('./screens/ProductDetail.jsx'));
const MyFigura = lazy(() => import('./screens/MyFigura.jsx'));
const Collection = lazy(() => import('./screens/Collection.jsx'));
const Profile = lazy(() => import('./screens/Profile.jsx'));
const InfoPage = lazy(() => import('./screens/InfoPage.jsx'));

function Routed() {
  const location = useLocation();
  const background = location.state?.background;
  return (
    <>
      <Suspense fallback={<PageFallback />}>
        <Routes location={background || location}>
          <Route path="/" element={<Feed />} />
          <Route path="/search" element={<Search />} />
          <Route path="/product/:id" element={<><Feed /><ProductDetail /></>} />
          <Route path="/me" element={<MyFigura />} />
          <Route path="/me/profile" element={<Profile />} />
          <Route path="/me/:collection" element={<Collection />} />
          <Route path="/about" element={<InfoPage page="about" />} />
          <Route path="/stores" element={<InfoPage page="stores" />} />
          <Route path="/privacy" element={<InfoPage page="privacy" />} />
          <Route path="*" element={<Feed />} />
        </Routes>
      </Suspense>
      {background && (
        <Suspense fallback={null}>
          <Routes>
            <Route path="/product/:id" element={<ProductDetail />} />
          </Routes>
        </Suspense>
      )}
    </>
  );
}

function PageFallback() {
  return <div className="page-fallback"><div className="spinner" /></div>;
}

function OfflineBanner() {
  const [online, setOnline] = useState(typeof navigator === 'undefined' ? true : navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true), off = () => setOnline(false);
    window.addEventListener('online', on); window.addEventListener('offline', off);
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', off); };
  }, []);
  if (online) return null;
  return <div className="offline-banner" role="status"><Icon name="offline" size={13} style={{ verticalAlign: -2, marginRight: 6 }} />You’re offline. Your selections and text are kept.</div>;
}

function Shell() {
  const { state, patch } = useStore();
  const [showIntro, setShowIntro] = useState(() => !state.introSeen);
  return (
    <div className="app">
      <OfflineBanner />
      <ErrorBoundary>
        <Routed />
        <SheetHost />
      </ErrorBoundary>
      <Toasts />
      {config.useMocks && <div className="demo-banner" aria-hidden="true">Demo · sample data</div>}
      {showIntro && <Intro onDone={() => { patch({ introSeen: true }); setShowIntro(false); }} />}
    </div>
  );
}

export default function App() {
  return (
    <StoreProvider>
      <UIProvider>
        <FlowProvider>
          <Shell />
        </FlowProvider>
      </UIProvider>
    </StoreProvider>
  );
}
