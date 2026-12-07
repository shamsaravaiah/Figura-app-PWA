// Currency handling. Products keep their ORIGINAL price + currency; we only convert for display.
// Rates are "SEK per 1 unit" and come from /api/rates in production.
export const CURRENCIES = [
  { code: 'SEK', name: 'Swedish krona', flag: '🇸🇪' },
  { code: 'INR', name: 'Indian rupee', flag: '🇮🇳' },
  { code: 'EUR', name: 'Euro', flag: '🇪🇺' },
  { code: 'USD', name: 'US dollar', flag: '🇺🇸' },
  { code: 'GBP', name: 'British pound', flag: '🇬🇧' },
  { code: 'NOK', name: 'Norwegian krone', flag: '🇳🇴' },
  { code: 'DKK', name: 'Danish krone', flag: '🇩🇰' }
];

const REGION_TO_CURRENCY = { SE: 'SEK', IN: 'INR', NO: 'NOK', DK: 'DKK', GB: 'GBP', US: 'USD', DE: 'EUR', FI: 'EUR', FR: 'EUR', NL: 'EUR', ES: 'EUR', IT: 'EUR', IE: 'EUR', AT: 'EUR', BE: 'EUR', PT: 'EUR' };

export function detectCurrency() {
  try {
    const langs = navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language];
    for (const l of langs) {
      const m = String(l || '').match(/[-_]([A-Za-z]{2})$/);
      if (m && REGION_TO_CURRENCY[m[1].toUpperCase()]) return REGION_TO_CURRENCY[m[1].toUpperCase()];
    }
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    if (/Calcutta|Kolkata/.test(tz)) return 'INR';
    if (/Stockholm/.test(tz)) return 'SEK';
  } catch { /* ignore */ }
  return 'SEK';
}

const KR = new Set(['SEK', 'NOK', 'DKK']);

export function formatMoney(amount, currency) {
  if (amount == null || Number.isNaN(amount)) return null;
  if (KR.has(currency)) {
    return String(Math.round(amount)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + ' kr';
  }
  try {
    const locale = currency === 'INR' ? 'en-IN' : 'en';
    return new Intl.NumberFormat(locale, { style: 'currency', currency, maximumFractionDigits: 0 }).format(amount);
  } catch {
    return `${Math.round(amount)} ${currency}`;
  }
}

/** Convert {amount,currency} to target. Returns null if rate unknown (never relabel). */
export function convert(price, target, rates) {
  if (!price || price.amount == null) return null;
  if (price.currency === target) return price.amount;
  const from = rates?.[price.currency];
  const to = rates?.[target];
  if (!from || !to) return null;
  return (price.amount * from) / to;
}

/** Display model for a price: main string, whether converted, original string. */
export function priceView(price, target, rates) {
  if (!price || price.amount == null) return { main: null, converted: false, original: null };
  const original = formatMoney(price.amount, price.currency);
  if (price.currency === target) return { main: original, converted: false, original };
  const c = convert(price, target, rates);
  if (c == null) return { main: original, converted: false, original }; // rate unavailable → show original currency
  return { main: '≈ ' + formatMoney(c, target), converted: true, original, value: c };
}

export function toBase(price, rates, target = 'SEK') {
  const v = convert(price, target, rates);
  return v == null ? null : v;
}
