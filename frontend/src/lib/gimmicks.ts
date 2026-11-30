import type { TeamMember } from '../api/client';

// Outside "Anything goes" a Pokémon gets ONE gimmick: Mega Evolution, a
// Z-Crystal, Terastallization or Gigantamax.
export type ItemKind = 'mega' | 'z';

// item slug -> its gimmick kind (items with no gimmick are left out),
// built from the item filter data's categories.
export function itemKindsFrom(
  data: Record<string, { c?: string }>,
): Record<string, ItemKind> {
  const out: Record<string, ItemKind> = {};
  for (const [slug, e] of Object.entries(data || {})) {
    if (e.c === 'mega-stones') out[slug] = 'mega';
    else if (e.c === 'z-crystals' || /ium-z$/.test(slug)) out[slug] = 'z';
  }
  return out;
}

export const isMegaName = (n: string) => /(^|-)mega(-|$)/.test(n || '');
export const isGmaxName = (n: string) => /(^|-)gmax(-|$)/.test(n || '');

// What the member's current gimmick rules out.
export function gimmickBlocks(
  m: TeamMember,
  kinds: Record<string, ItemKind>,
) {
  const held = m.item ? kinds[m.item] : undefined;
  const mega = isMegaName(m.name) || held === 'mega';
  const z = held === 'z';
  const gmax = isGmaxName(m.name);
  const tera = !!m.tera_type;
  return {
    // Tera is greyed out for a Mega, a Z-Crystal holder or a Gigantamax
    tera: mega || z || gmax,
    // the other gimmicks' items are not offered
    hideMega: z || tera || gmax,
    hideZ: mega || tera || gmax,
  };
}

// A member that somehow has two gimmicks (the rule set was switched from
// Anything goes) keeps its form / item and loses the Tera type and any
// Z-Crystal a Mega / Gigantamax is holding.
export function enforceOneGimmick(
  m: TeamMember,
  kinds: Record<string, ItemKind>,
): TeamMember {
  if (!m.name) return m;
  const held = m.item ? kinds[m.item] : undefined;
  const form = isMegaName(m.name) || held === 'mega' || isGmaxName(m.name);
  let next = m;
  if ((form || held === 'z') && m.tera_type) next = { ...next, tera_type: '' };
  if (form && held === 'z') next = { ...next, item: '' };
  return next;
}
