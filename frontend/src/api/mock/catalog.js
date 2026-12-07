// DEV-ONLY sample data (spec 31.4: "Build every screen with dev-only sample data").
// Never shipped when VITE_USE_MOCKS=false — the real catalogue comes from /api/products.

const IMG = n => `/assets/products/${n}.webp`;
const SW = { Black: '#1c1c1f', Navy: '#26334a', Camel: '#9b7d52', Grey: '#8d9096', 'Light grey': '#c9ccd2', Olive: '#5a6147', Beige: '#cdb894', Cream: '#efe9dc', Brown: '#5a4334', 'Light blue': '#a9bcd6', Sage: '#8fa39b', Tan: '#a77c4f', White: '#f4f4f2', Khaki: '#b8aa8a' };
const FAMILY = { Black: 'Black', Navy: 'Navy', Camel: 'Beige', Grey: 'Grey', 'Light grey': 'Grey', Olive: 'Green', Beige: 'Beige', Cream: 'White', Brown: 'Brown', 'Light blue': 'Blue', Sage: 'Green', Tan: 'Beige', White: 'White', Khaki: 'Beige' };

const STORE_DOMAINS = {
  COS: 'cos.com', Zalando: 'zalando.se', ASOS: 'asos.com', Arket: 'arket.com', 'Mr Porter': 'mrporter.com',
  Boozt: 'boozt.com', Nelly: 'nelly.com', SSENSE: 'ssense.com', Myntra: 'myntra.com', JaySonStore: 'jaysonstore.com'
};
const searchUrl = (store, name) => {
  const d = STORE_DOMAINS[store];
  const q = encodeURIComponent(name);
  if (store === 'Zalando') return `https://www.zalando.se/catalog/?q=${q}`;
  if (store === 'ASOS') return `https://www.asos.com/search/?q=${q}`;
  if (store === 'Myntra') return `https://www.myntra.com/${q}`;
  return `https://www.${d}/search?q=${q}`;
};

const SIZES = (out = []) => ['XS', 'S', 'M', 'L', 'XL'].map(label => ({ label, stock: out.includes(label) ? 'out_of_stock' : 'unknown' }));
const WAIST = () => ['28', '30', '31', '32', '33', '34', '36'].map(label => ({ label, stock: 'unknown' }));

function color(name, images = null) { return { name, swatch: SW[name], family: FAMILY[name], images }; }

let t = Date.UTC(2026, 10, 10);
function P(o) {
  const colors = o.colors.map(c => (typeof c === 'string' ? color(c) : c));
  if (!colors[0].images) colors[0].images = o.images;
  return {
    sizes: SIZES(),
    care: null,
    sizeGuideUrl: null,
    imported: false,
    currencyNote: null,
    ...o,
    colors,
    storeDomain: STORE_DOMAINS[o.store],
    url: searchUrl(o.store, `${o.brand} ${o.name}`),
    addedAt: (t -= 3600_000 * 7)
  };
}

export const CATALOG = [
  P({ id: 'jay-parka', name: 'Down-Filled Parka', brand: 'JaySonStore', store: 'JaySonStore', category: 'Coats', role: 'outerwear', price: { amount: 11995, currency: 'SEK' },
    images: [IMG('parka-black'), '/assets/tryon/vto3.webp'], colors: [color('Black', [IMG('parka-black'), '/assets/tryon/vto3.webp']), 'Navy', 'Olive'],
    description: 'Hip-length parka filled with responsibly sourced down, with a fur-free hood, two-way zip and storm flap.', materials: 'Shell: 100% polyester. Filling: 90% down, 10% feathers.', care: 'Professional dry clean only.', materialTags: ['Down', 'Polyester'], sizeGuideUrl: 'https://www.jaysonstore.com/size-guide' }),
  P({ id: 'c25', name: 'Hooded Down Parka', brand: 'Northline', store: 'Zalando', category: 'Coats', role: 'outerwear', price: { amount: 3290, currency: 'SEK' }, images: [IMG('p25')], colors: ['Navy', 'Black'],
    description: 'Warm down-filled parka with a detachable hood, two-way zip and storm flap.', materials: 'Shell: 100% recycled polyester. Filling: 80% down, 20% feathers.', care: 'Machine wash 30°C, tumble dry low with dryer balls.', materialTags: ['Down', 'Polyester'] }),
  P({ id: 'c05', name: 'Padded Funnel Jacket', brand: 'Arc Studio', store: 'COS', category: 'Jackets', role: 'outerwear', price: { amount: 1590, currency: 'SEK' }, images: [IMG('p05')], colors: ['Black'],
    description: 'Lightweight padded jacket with a high funnel neck and hidden zip pockets.', materials: '100% nylon. Padding: 100% polyester.', materialTags: ['Nylon'] }),
  P({ id: 'c18', name: 'Technical Hooded Parka', brand: 'Högland', store: 'Boozt', category: 'Coats', role: 'outerwear', price: { amount: 3890, currency: 'SEK' }, images: [IMG('p18')], colors: ['Cream'],
    description: 'Waterproof parka with taped seams, an adjustable hood and a sleeve utility pocket.', materials: '100% nylon with PU membrane.', care: 'Machine wash 30°C. Do not tumble dry.', materialTags: ['Nylon'], sizeGuideUrl: 'https://www.boozt.com/size-guide' }),
  P({ id: 'c03', name: 'Wool Peacoat', brand: 'Maison Grå', store: 'Arket', category: 'Coats', role: 'outerwear', price: { amount: 2450, currency: 'SEK' }, images: [IMG('p03')], colors: ['Black', 'Camel'],
    description: 'Double-breasted peacoat in a dense wool blend with wide lapels and anchor buttons.', materials: '70% wool, 30% polyamide.', care: 'Dry clean only.', materialTags: ['Wool'] }),
  P({ id: 'c14', name: 'Quilted Hybrid Jacket', brand: 'Oslo Works', store: 'Zalando', category: 'Jackets', role: 'outerwear', price: { amount: 2390, currency: 'SEK' }, images: [IMG('p14')], colors: ['Light grey'],
    description: 'Quilted front panels with stretch-knit sleeves and hood for layering on cold days.', materials: 'Body: 100% nylon. Sleeves: 92% polyester, 8% elastane.', materialTags: ['Nylon', 'Polyester'] }),
  P({ id: 'c17', name: 'Belted Trench Coat', brand: 'Terra', store: 'Mr Porter', category: 'Coats', role: 'outerwear', price: { amount: 189, currency: 'GBP' }, images: [IMG('p17')], colors: ['Olive', 'Beige'],
    description: 'Classic double-breasted trench with a removable belt and storm flaps.', materials: '100% organic cotton gabardine.', care: 'Dry clean only.', materialTags: ['Cotton'] }),
  P({ id: 'c01', name: 'Classic Trench', brand: 'Blank Co', store: 'Nelly', category: 'Coats', role: 'outerwear', price: { amount: 4590, currency: 'SEK' }, images: [IMG('p01')], colors: ['Cream'],
    description: 'Single-breasted trench in water-repellent cotton with a check lining and belted waist.', materials: '100% cotton.', materialTags: ['Cotton'] }),
  P({ id: 'c10', name: 'Harrington Jacket', brand: 'Klar', store: 'ASOS', category: 'Jackets', role: 'outerwear', price: { amount: 1890, currency: 'SEK' }, images: [IMG('p10')], colors: ['Black'],
    description: 'Short zip jacket with a stand collar, ribbed cuffs and hem.', materials: '65% polyester, 35% cotton.', materialTags: ['Cotton', 'Polyester'] }),
  P({ id: 'c06', name: 'Zip Bomber', brand: 'Fält', store: 'Myntra', category: 'Jackets', role: 'outerwear', price: { amount: 6499, currency: 'INR' }, images: [IMG('p06')], colors: ['Navy'],
    description: 'Clean bomber with a two-way zip, ribbed trims and side welt pockets.', materials: '100% polyester.', materialTags: ['Polyester'] }),
  P({ id: 'c02', name: 'Corduroy Trucker', brand: 'Syd Denim', store: 'Arket', category: 'Jackets', role: 'outerwear', price: { amount: 1490, currency: 'SEK' }, images: [IMG('p02')], colors: ['Brown'],
    description: 'Boxy trucker jacket in soft wide-wale corduroy with chest pockets.', materials: '100% cotton.', materialTags: ['Cotton'] }),
  P({ id: 'grid', name: 'Grid Hybrid Jacket', brand: 'Oslo Works', store: 'SSENSE', category: 'Jackets', role: 'outerwear', price: { amount: 245, currency: 'USD' }, images: [IMG('p19')],
    colors: [color('Black', [IMG('p19')]), color('Navy', [IMG('p20')]), color('Light grey', [IMG('p21')])],
    description: 'Lightweight training jacket with a grid-quilted chest panel and mock neck.', materials: '100% polyester.', care: 'Machine wash 30°C inside out.', materialTags: ['Polyester'] }),
  P({ id: 'c12', name: 'Storm Shell Jacket', brand: 'Northline', store: 'Boozt', category: 'Jackets', role: 'outerwear', price: { amount: 1990, currency: 'SEK' }, images: [IMG('p12')], colors: ['Khaki'],
    description: 'Water-resistant shell with colour-blocked panels and an adjustable hem.', materials: '100% nylon.', materialTags: ['Nylon'] }),
  P({ id: 'c13', name: 'Hooded Windbreaker', brand: 'Northline', store: 'Zalando', category: 'Jackets', role: 'outerwear', price: { amount: 1290, currency: 'SEK' }, images: [IMG('p13')], colors: ['Light grey'],
    description: 'Packable windbreaker with a drawcord hood and zip pockets.', materials: '100% polyester.', materialTags: ['Polyester'] }),
  P({ id: 'c16', name: 'Cotton Harrington', brand: 'Vega', store: 'Mr Porter', category: 'Jackets', role: 'outerwear', price: { amount: 210, currency: 'GBP' }, images: [IMG('p16')], colors: ['Beige'],
    description: 'Harrington in washed cotton twill with a check lining.', materials: '100% cotton.', materialTags: ['Cotton'] }),
  P({ id: 'c08', name: 'Tie-Front Chore Jacket', brand: 'Stilla', store: 'COS', category: 'Jackets', role: 'outerwear', price: { amount: 1750, currency: 'SEK' }, images: [IMG('p08')], colors: ['Sage'],
    description: 'Relaxed chore jacket with tie fastenings and patch pockets.', materials: '55% linen, 45% cotton.', materialTags: ['Cotton'] }),
  P({ id: 'c11', name: 'Zip Track Suit', brand: 'Arc Studio', store: 'Zalando', category: 'Tracksuits', role: 'one_piece', price: { amount: 1450, currency: 'SEK' }, images: [IMG('p11')], colors: ['Navy'],
    description: 'Two-piece track suit with a zip jacket and tapered trousers, sold as a set.', materials: '100% polyester.', materialTags: ['Polyester'] }),
  P({ id: 'c26', name: 'Wool Overshirt', brand: 'Stilla', store: 'Arket', category: 'Shirts', role: 'mid_top', price: { amount: 1590, currency: 'SEK' }, images: [IMG('p26')], colors: ['Grey'],
    description: 'Overshirt in brushed wool flannel with two flap pockets.', materials: '80% wool, 20% polyamide.', materialTags: ['Wool'] }),
  P({ id: 'c30', name: 'Wool Shirt Jacket', brand: 'Maison Grå', store: 'Nelly', category: 'Shirts', role: 'mid_top', price: { amount: 1990, currency: 'SEK' }, images: [IMG('p30')], colors: ['Cream'],
    description: 'Soft shirt jacket with a spread collar and chest pockets.', materials: '60% wool, 40% polyester.', materialTags: ['Wool', 'Polyester'] }),
  P({ id: 'c09', name: 'Zip Knit Cardigan', brand: 'Hamn', store: 'Boozt', category: 'Knitwear', role: 'mid_top', price: { amount: 1290, currency: 'SEK' }, images: [IMG('p09')], colors: ['Black'],
    description: 'Fine-knit cardigan with a funnel neck and full zip.', materials: '100% merino wool.', materialTags: ['Wool'] }),
  P({ id: 'c15', name: 'Zip Hoodie', brand: 'Terra', store: 'Zalando', category: 'Hoodies', role: 'mid_top', price: { amount: 1190, currency: 'SEK' }, images: [IMG('p15')], colors: ['Beige'],
    description: 'Heavyweight zip hoodie in brushed-back cotton.', materials: '80% cotton, 20% polyester.', materialTags: ['Cotton'] }),
  P({ id: 'c04', name: 'Fleece Hoodie', brand: 'Mjuk', store: 'ASOS', category: 'Hoodies', role: 'mid_top', price: { amount: 890, currency: 'SEK' }, images: [IMG('p04')], colors: ['Olive'],
    description: 'Pullover hoodie in soft fleece with a kangaroo pocket.', materials: '100% polyester fleece.', materialTags: ['Fleece', 'Polyester'] }),
  P({ id: 'c22', name: 'Logo Crewneck', brand: 'Acqua Limone', store: 'Boozt', category: 'Sweatshirts', role: 'mid_top', price: { amount: 999, currency: 'SEK' }, images: [IMG('p22')], colors: ['Black'],
    description: 'Crewneck sweatshirt with a printed chest logo.', materials: '100% organic cotton.', materialTags: ['Cotton'] }),
  P({ id: 'c24', hidden: true, name: 'Merino Crew Sweater', brand: 'Dedicated', store: 'Boozt', category: 'Knitwear', role: 'mid_top', price: { amount: 890, currency: 'SEK' }, images: [IMG('p24')], colors: ['Camel', 'Grey'],
    description: 'Fine-gauge crew-neck sweater in soft merino wool with ribbed trims.', materials: '100% merino wool.', care: 'Dry clean only.', materialTags: ['Wool'] }),
  P({ id: 'c07', name: 'Knitted Polo', brand: 'Hamn', store: 'COS', category: 'Knitwear', role: 'base_top', price: { amount: 990, currency: 'SEK' }, images: [IMG('p07')], colors: ['Light blue'],
    description: 'Long-sleeve polo in a fine cotton knit.', materials: '100% cotton.', materialTags: ['Cotton'] }),
  P({ id: 'c23', name: 'Check Flannel Shirt', brand: 'Skugga', store: 'Arket', category: 'Shirts', role: 'base_top', price: { amount: 790, currency: 'SEK' }, images: [IMG('p23')], colors: ['Beige'],
    description: 'Soft flannel shirt in a small check with a button-down collar.', materials: '100% cotton.', materialTags: ['Cotton'] }),
  P({ id: 'c28', name: 'Poplin Shirt', brand: 'Skugga', store: 'Myntra', category: 'Shirts', role: 'base_top', price: { amount: 2299, currency: 'INR' }, images: [IMG('p28')], colors: ['Light blue'],
    description: 'Crisp cotton poplin shirt with a cutaway collar.', materials: '100% cotton.', materialTags: ['Cotton'] }),
  P({ id: 'c29', name: 'Slim Jeans', brand: 'Syd Denim', store: 'Zalando', category: 'Trousers', role: 'bottom', price: { amount: 1090, currency: 'SEK' }, images: [IMG('p29')], colors: ['Black'], sizes: WAIST(),
    description: 'Five-pocket slim jeans in rigid black denim.', materials: '99% cotton, 1% elastane.', materialTags: ['Cotton'] }),
  P({ id: 'c27', name: 'Carpenter Pants', brand: 'Lode', store: 'ASOS', category: 'Trousers', role: 'bottom', price: { amount: 990, currency: 'SEK' }, images: [IMG('p27')], colors: ['Tan'], sizes: WAIST(),
    description: 'Relaxed carpenter trousers in heavy cotton canvas with a hammer loop.', materials: '100% cotton canvas.', materialTags: ['Cotton'] })
];

export const FACETS = (() => {
  const uniq = a => [...new Set(a)].sort((x, y) => x.localeCompare(y));
  return {
    category: uniq(CATALOG.filter(p => !p.hidden).map(p => p.category)),
    brand: uniq(CATALOG.filter(p => !p.hidden).map(p => p.brand)),
    store: uniq(CATALOG.map(p => p.store)),
    color: ['Black', 'White', 'Grey', 'Beige', 'Brown', 'Green', 'Blue', 'Navy'],
    material: ['Cotton', 'Wool', 'Down', 'Nylon', 'Polyester', 'Fleece'],
    colorSwatch: { Black: '#111', White: '#f4f4f2', Grey: '#8d9096', Beige: '#cdb894', Brown: '#5a4334', Green: '#56604a', Blue: '#a9bcd6', Navy: '#1f2a4a' }
  };
})();

// Product pages Figura can "import" in demo mode (keyed by host). Anything else fails honestly.
export const IMPORTABLE = {
  'boozt.com': { template: 'c24', existing: false },
  'jaysonstore.com': { productId: 'jay-parka', existing: true },
  'jaysonstore.se': { productId: 'jay-parka', existing: true }
};

export const DEMO_MEASUREMENTS = { height: 182, chest: 102, waist: 84, hips: 98, shoulders: 46, sleeve: 64, inseam: 81, neck: 39 };

export const RATES = { SEK: 1, INR: 0.125, EUR: 11.5, USD: 10.5, GBP: 13.4, NOK: 0.98, DKK: 1.54 };
