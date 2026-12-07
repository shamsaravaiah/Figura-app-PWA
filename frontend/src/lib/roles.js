// Outfit roles. One garment per role; one_piece replaces top + bottom layers.
export const ROLES = ['base_top', 'mid_top', 'outerwear', 'bottom', 'one_piece'];
export const ROLE_LABEL = {
  base_top: 'Top', mid_top: 'Middle layer', outerwear: 'Outerwear', bottom: 'Bottom', one_piece: 'One-piece'
};
const CONFLICTS = {
  one_piece: ['base_top', 'mid_top', 'bottom', 'one_piece'],
  base_top: ['base_top', 'one_piece'],
  mid_top: ['mid_top', 'one_piece'],
  bottom: ['bottom', 'one_piece'],
  outerwear: ['outerwear']
};

/** Returns garments that would be replaced if `role` is added. */
export function conflictsFor(role, selection, getRole) {
  const hit = CONFLICTS[role] || [role];
  return selection.filter(s => hit.includes(getRole(s)));
}

/** Add an item; returns { next, replaced } so the UI can offer Undo. */
export function addToOutfit(item, selection, getRole) {
  const replaced = conflictsFor(getRole(item), selection, getRole);
  const next = selection.filter(s => !replaced.includes(s)).concat(item);
  // Order layers bottom-up for a natural visual order.
  const order = { one_piece: 0, base_top: 1, bottom: 2, mid_top: 3, outerwear: 4 };
  next.sort((a, b) => order[getRole(a)] - order[getRole(b)]);
  return { next, replaced };
}
