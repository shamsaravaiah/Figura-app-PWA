// DEV-ONLY rule-based stand-in for the Figura Stylist (/api/stylist runs the real LLM server-side).
// Rules from the spec: no invented stock, prices or fabric; size answers only from real data.
import { parseFilterQuery } from '../../lib/filters.js';
import { recommendSize } from './fit.js';

function likedProducts(liked, products) {
  const ids = Array.isArray(liked)
    ? liked.map(x => (typeof x === 'string' ? x : x?.id)).filter(Boolean)
    : Object.keys(liked || {});
  return ids.map(id => products.find(p => p.id === id)).filter(Boolean);
}

function contextBlurb({ measurements, fitPref, liked, outfits, wardrobe, user }) {
  const bits = [];
  if (user?.name) bits.push(`for ${String(user.name).split(' ')[0]}`);
  if (fitPref) bits.push(`${fitPref} fit`);
  if (measurements && typeof measurements === 'object') {
    const keys = Object.keys(measurements).filter(k => measurements[k] != null);
    if (keys.length) bits.push('with your measurements');
  }
  if (wardrobe?.length) bits.push(`${wardrobe.length} wardrobe piece${wardrobe.length === 1 ? '' : 's'}`);
  if (liked?.length || (liked && typeof liked === 'object' && Object.keys(liked).length)) {
    const n = Array.isArray(liked) ? liked.length : Object.keys(liked).length;
    bits.push(`${n} liked`);
  }
  if (outfits?.length) bits.push(`${outfits.length} saved outfit${outfits.length === 1 ? '' : 's'}`);
  return bits.length ? ` Using your profile (${bits.join(', ')}).` : '';
}

export function stylistReply({
  mode, context, text, products, measurements, wardrobe, facets,
  fitPref, liked, outfits, user,
}) {
  const t = text.toLowerCase();
  const visible = products.filter(p => !p.hidden);
  const blurb = contextBlurb({ measurements, fitPref, liked, outfits, wardrobe, user });
  const likes = likedProducts(liked, visible);

  if (mode === 'context' && context?.product) {
    const p = context.product;
    if (/size|take|fit|\b(xs|s|m|l|xl)\b/.test(t) && !/pants|trousers|suit|go with|similar/.test(t)) {
      const r = recommendSize(p, measurements, fitPref);
      if (!r.recommended) return { text: 'I don’t have your measurements yet, so I can’t give a size. Add them in My profile and ask again.' };
      return { text: `Yes — size ${r.recommended} is your recommended size for the ${p.name} (${fitPref || 'regular'} fit). ${r.detail}${r.uncertainty ? ' ' + r.uncertainty : ''}${blurb}` };
    }
    if (/thick|layer|over/.test(t)) {
      const r = recommendSize(p, measurements, 'relaxed');
      return { text: r.recommended ? `For a thick sweater underneath, go for ${r.recommended}. ${r.detail}${blurb}` : 'I need your measurements to answer that precisely.' };
    }
    if (/pants|trousers|jeans|bottom|go with|suit/.test(t)) {
      const bottoms = visible.filter(x => x.role === 'bottom').slice(0, 2);
      const likeHint = likes[0] ? ` You also liked ${likes[0].name}, which could work in a similar palette.` : '';
      return { text: `Dark, straight trousers balance the volume of the ${p.name}.${likeHint}${blurb}`, products: bottoms };
    }
    if (/similar|like this|navy|black|alternative/.test(t)) {
      const col = (parseFilterQuery(text).color || [])[0];
      const sims = visible.filter(x => x.id !== p.id && x.category === p.category && (!col || x.colors.some(c => c.family === col))).slice(0, 4);
      return sims.length ? { text: `Here are similar pieces in the catalogue:${blurb}`, products: sims } : { text: 'I couldn’t find a close match in the catalogue right now. You can paste a link from any store to bring one in.' };
    }
    return { text: `Ask me anything about the ${p.name} on you — size, what to wear with it, or similar pieces.${blurb}` };
  }

  if (/own|wardrobe|closet/.test(t)) {
    if (!wardrobe?.length) return { text: 'Your wardrobe is empty. Add a garment you own and I’ll style it.' };
    const w = wardrobe[0];
    const matches = visible.filter(x => x.role !== w.role).slice(0, 2);
    return {
      text: `Let’s style your ${w.name}${wardrobe.length > 1 ? ` (and ${wardrobe.length - 1} more from your closet)` : ''}.${blurb}`,
      products: matches,
    };
  }
  if (/choose between|which one|compare/.test(t)) {
    if (likes.length >= 2) {
      return {
        text: `Comparing two of your likes: ${likes[0].name} vs ${likes[1].name}. Open one and tap chat on the result for a fit-aware comparison.${blurb}`,
        products: likes.slice(0, 2),
      };
    }
    return { text: `Like the two garments you’re deciding between, then ask me again — or open one and tap the chat icon on the result to compare it on you.${blurb}` };
  }
  if (/occasion|wedding|dinner|office|interview|date/.test(t)) {
    const coat = visible.find(x => x.id === 'c03');
    const knit = visible.find(x => x.id === 'c09');
    const jeans = visible.find(x => x.id === 'c29');
    const outfitHint = outfits?.[0]?.name ? ` Your saved “${outfits[0].name}” is a useful starting point.` : '';
    return { text: `For a smart winter occasion: a wool peacoat over a fine knit with dark slim trousers.${outfitHint}${blurb}`, products: [coat, knit, jeans].filter(Boolean) };
  }
  if (likes.length && /like|loved|saved|favourite|favorite/.test(t)) {
    return { text: `Based on pieces you’ve liked:${blurb}`, products: likes.slice(0, 4) };
  }
  const f = parseFilterQuery(text, facets);
  let list = visible;
  if (f.category) list = list.filter(p => f.category.includes(p.category));
  if (f.color) list = list.filter(p => p.colors.some(c => f.color.includes(c.family)));
  if (f.material) list = list.filter(p => p.materialTags?.some(m => f.material.includes(m)));
  if (f.brand) list = list.filter(p => f.brand.includes(p.brand));
  if (!f.category && !f.color && !f.material && !f.brand) {
    return { text: `Tell me what you’re looking for — a garment, colour, material or budget — and I’ll find it.${blurb}` };
  }
  if (!list.length) return { text: 'I couldn’t find that in the catalogue right now. Paste a product link from any store and I can bring it in.' };
  return { text: `Here ${list.length === 1 ? 'is one piece' : 'are some pieces'} from the catalogue that match:${blurb}`, products: list.slice(0, 4), maxPrice: f.maxPrice };
}
