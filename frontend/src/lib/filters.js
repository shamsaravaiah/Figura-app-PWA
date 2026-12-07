import { toBase } from './currency.js';

export const SORTS = ['Recommended', 'Recently added', 'Price: low to high', 'Price: high to low'];
export const EMPTY_FILTERS = { category: [], brand: [], store: [], color: [], material: [], maxPrice: null };
export const PRICE_MAX_SEK = 5000;

export function activeFilterCount(f) {
  return ['category', 'brand', 'store', 'color', 'material'].reduce((n, k) => n + (f[k]?.length || 0), 0) + (f.maxPrice != null ? 1 : 0);
}

export function applyFilters(products, filters, sort, rates) {
  const f = filters || EMPTY_FILTERS;
  const has = (k, v) => !f[k]?.length || f[k].includes(v);
  let out = products.filter(p => {
    if (!has('category', p.category)) return false;
    if (!has('brand', p.brand)) return false;
    if (!has('store', p.store)) return false;
    if (f.color?.length && !p.colors?.some(c => {
      const fam = c.family || c.name;
      const name = c.name;
      return f.color.includes(fam) || f.color.includes(name) ||
        f.color.some(fc => String(fam || '').toLowerCase().includes(String(fc).toLowerCase()) ||
          String(name || '').toLowerCase().includes(String(fc).toLowerCase()));
    })) return false;
    if (f.material?.length && !p.materialTags?.some(m =>
      f.material.includes(m) || f.material.some(fm => String(m || '').toLowerCase().includes(String(fm).toLowerCase()))
    )) return false;
    if (f.maxPrice != null) {
      const v = toBase(p.price, rates); // unknown price ≠ 0 → excluded from a price band
      if (v == null || v > f.maxPrice) return false;
    }
    return true;
  });
  const val = p => toBase(p.price, rates);
  if (sort === 'Price: low to high' || sort === 'Price: high to low') {
    const dir = sort === 'Price: low to high' ? 1 : -1;
    out = out.slice().sort((a, b) => {
      const x = val(a), y = val(b);
      if (x == null) return 1; if (y == null) return -1;
      return (x - y) * dir;
    });
  } else if (sort === 'Recently added') {
    out = out.slice().sort((a, b) => (b.addedAt || 0) - (a.addedAt || 0));
  }
  return out;
}

export function matchesQuery(p, q) {
  const t = q.trim().toLowerCase();
  if (!t) return true;
  return [p.name, p.brand, p.store, p.category, p.role, ...(p.colors || []).map(c => c.name)]
    .filter(Boolean).some(s => s.toLowerCase().includes(t));
}

/** Natural-language filter query: "black wool coat under 2000". */
export function parseFilterQuery(text, facets) {
  const t = ' ' + String(text || '').toLowerCase().replace(/[.,!?]/g, ' ') + ' ';
  const has = w => new RegExp('[^a-zåäö]' + w + '[^a-zåäö]').test(t);
  const pick = map => Object.keys(map).filter(k => map[k].some(has));
  const out = {};
  const category = pick({ Coats: ['coats?', 'parkas?', 'trench(es)?', 'peacoats?', 'overcoats?'], Jackets: ['jackets?', 'bombers?', 'puffers?', 'harrington'], Knitwear: ['knit(wear)?', 'sweaters?', 'cardigans?', 'jumpers?'], Hoodies: ['hoodies?'], Sweatshirts: ['sweatshirts?', 'crewnecks?'], Shirts: ['shirts?', 'overshirts?'], Trousers: ['trousers', 'pants', 'jeans', 'chinos'], Tracksuits: ['tracksuits?'] });
  const color = pick({ Black: ['black'], White: ['white', 'cream', 'off-white'], Grey: ['gr[ae]y'], Beige: ['beige', 'camel', 'tan'], Brown: ['brown'], Green: ['green', 'olive'], Blue: ['blue'], Navy: ['navy'] });
  const material = pick({ Cotton: ['cotton'], Wool: ['wool', 'merino'], Down: ['down'], Nylon: ['nylon'], Polyester: ['polyester'], Fleece: ['fleece'] });
  const brand = (facets?.brand || []).filter(b => t.includes(' ' + b.toLowerCase()));
  const store = (facets?.store || []).filter(s => t.includes(' ' + s.toLowerCase()));
  if (category.length) out.category = category;
  if (color.length) out.color = color;
  if (material.length) out.material = material;
  if (brand.length) out.brand = brand;
  if (store.length) out.store = store;
  const m = t.match(/(under|below|max|less than|<)\s*[$₹€£]?\s*(\d[\d\s]*\d|\d)/);
  if (m) out.maxPrice = Math.max(100, Math.min(PRICE_MAX_SEK, parseInt(m[2].replace(/\s/g, ''), 10)));
  return out;
}
