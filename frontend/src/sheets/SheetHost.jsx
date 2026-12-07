import { lazy, Suspense } from 'react';
import { useUI } from '../state/ui.jsx';
import SignInSheet from './SignInSheet.jsx';
import PhotoSheet from './PhotoSheet.jsx';
import { FilterSheet, SortSheet } from './FilterSheet.jsx';

const ResultSheet = lazy(() => import('./ResultSheet.jsx'));
const HowItFitsSheet = lazy(() => import('./HowItFitsSheet.jsx'));
const BuilderSheet = lazy(() => import('./BuilderSheet.jsx'));
const ShopSheet = lazy(() => import('./ShopSheet.jsx'));
const SaveDialog = lazy(() => import('./SaveDialog.jsx'));
const StylistSheet = lazy(() => import('./StylistSheet.jsx'));
const CurrencySheet = lazy(() => import('./CurrencySheet.jsx'));
const BrandMenuSheet = lazy(() => import('./BrandMenuSheet.jsx'));
const SavedOutfitSheet = lazy(() => import('./SavedOutfitSheet.jsx'));
const ZoomView = lazy(() => import('./ZoomView.jsx'));
const ConfirmDialog = lazy(() => import('./ConfirmDialog.jsx'));
const WardrobeAddSheet = lazy(() => import('./WardrobeAddSheet.jsx'));

const REGISTRY = {
  signIn: SignInSheet, photo: PhotoSheet, filter: FilterSheet, sort: SortSheet,
  result: ResultSheet, howItFits: HowItFitsSheet, builder: BuilderSheet, shop: ShopSheet, save: SaveDialog,
  stylist: StylistSheet, currency: CurrencySheet, brandMenu: BrandMenuSheet, savedOutfit: SavedOutfitSheet,
  zoom: ZoomView, confirm: ConfirmDialog, wardrobeAdd: WardrobeAddSheet
};

export function SheetHost() {
  const { sheets, close } = useUI();
  const live = sheets.filter(s => !s.closing);
  const topKey = live[live.length - 1]?.key;
  return (
    <Suspense fallback={null}>
      {sheets.map(s => {
        const C = REGISTRY[s.type];
        if (!C) return null;
        return <C key={s.key} sheetKey={s.key} {...s.props} closing={s.closing} isTop={s.key === topKey} onClose={() => close(s.key)} />;
      })}
    </Suspense>
  );
}
