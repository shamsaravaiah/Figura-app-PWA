// DEV-ONLY stand-in for "Jean's sizing model". Real model runs server-side (/api/fit).
const CHART = {
  outerwear: { key: 'chest', ranges: { XS: [86, 91], S: [92, 98], M: [99, 105], L: [106, 112], XL: [113, 119] } },
  mid_top: { key: 'chest', ranges: { XS: [84, 89], S: [90, 95], M: [96, 102], L: [103, 109], XL: [110, 116] } },
  base_top: { key: 'chest', ranges: { XS: [84, 89], S: [90, 95], M: [96, 102], L: [103, 109], XL: [110, 116] } },
  one_piece: { key: 'chest', ranges: { XS: [84, 89], S: [90, 95], M: [96, 102], L: [103, 109], XL: [110, 116] } },
  bottom: { key: 'waist', ranges: { 28: [70, 73], 30: [74, 77], 31: [78, 80], 32: [81, 83], 33: [84, 86], 34: [87, 89], 36: [90, 95] } }
};
const AREA = { chest: 'chest and shoulders', waist: 'waist and hips' };

export function recommendSize(product, measurements, preference = 'regular') {
  const chart = CHART[product.role];
  if (!chart || !measurements || measurements[chart.key] == null) {
    return { recommended: null, reason: 'We need your measurements to recommend a size.', confidence: 'none' };
  }
  const labels = product.sizes.map(s => s.label).filter(l => chart.ranges[l]);
  const v = measurements[chart.key];
  let idx = labels.findIndex(l => v >= chart.ranges[l][0] && v <= chart.ranges[l][1]);
  let confidence = 'high';
  if (idx < 0) {
    confidence = 'low';
    idx = v < chart.ranges[labels[0]][0] ? 0 : labels.length - 1;
  } else {
    const [lo, hi] = chart.ranges[labels[idx]];
    const pos = (v - lo) / Math.max(1, hi - lo);
    if (preference === 'relaxed' && pos > 0.45 && idx < labels.length - 1) idx += 1;
    if (preference === 'slim' && pos < 0.35 && idx > 0) idx -= 1;
    if (pos < 0.12 || pos > 0.88) confidence = 'medium';
  }
  const size = labels[idx];
  const fitText = {
    regular: `Sits cleanly across the ${AREA[chart.key]} with comfortable room through the body.`,
    slim: `A closer fit across the ${AREA[chart.key]}. Less room for thick layers underneath.`,
    relaxed: `Extra room through the body — easy to layer over a thick sweater.`
  }[preference];
  return {
    recommended: size,
    preference,
    confidence,
    headline: `${size} — Your perfect fit`,
    detail: fitText,
    uncertainty: confidence === 'high' ? null : 'Your measurements sit between two sizes, so this is less certain. Check the store’s size guide.',
    basis: { measurement: chart.key, value: v }
  };
}

export function describeSize(product, size, measurements) {
  const rec = recommendSize(product, measurements, 'regular');
  if (!rec.recommended || !size) return null;
  const labels = product.sizes.map(s => s.label);
  const d = labels.indexOf(size) - labels.indexOf(rec.recommended);
  if (d === 0) return { tone: 'success', text: 'Recommended for you' };
  return { tone: 'warning', text: d > 0 ? 'Looser than your recommended size' : 'Tighter than your recommended size' };
}
