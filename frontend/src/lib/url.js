export function looksLikeUrl(s) {
  const t = String(s || '').trim();
  if (!t || /\s/.test(t)) return false;
  return /^https?:\/\//i.test(t) || /^[a-z0-9-]+(\.[a-z0-9-]+)+(\/|$)/i.test(t);
}
export function normalizeUrl(s) {
  let u = String(s || '').trim();
  if (!/^https?:\/\//i.test(u)) u = 'https://' + u;
  return u;
}
export function hostOf(u) {
  try { return new URL(normalizeUrl(u)).hostname.replace(/^www\./, ''); } catch { return ''; }
}
