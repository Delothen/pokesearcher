// The 25 natures (same data as the backend's `data/nature_list.json`). A
// nature boosts one of the five non-HP stats by 10% and lowers another by
// 10% (the five neutral natures affect nothing). HP is never affected.
export interface Nature {
  slug: string;
  label: string;
  boost: string | null;   // stat name: Attack / Defense / Sp. Atk / Sp. Def / Speed
  decrease: string | null;
}

export const NATURES: Nature[] = [
  { slug: 'adamant', label: 'Adamant', boost: 'Attack', decrease: 'Sp. Atk' },
  { slug: 'bashful', label: 'Bashful', boost: null, decrease: null },
  { slug: 'bold', label: 'Bold', boost: 'Defense', decrease: 'Attack' },
  { slug: 'brave', label: 'Brave', boost: 'Attack', decrease: 'Speed' },
  { slug: 'calm', label: 'Calm', boost: 'Sp. Def', decrease: 'Attack' },
  { slug: 'careful', label: 'Careful', boost: 'Sp. Def', decrease: 'Sp. Atk' },
  { slug: 'docile', label: 'Docile', boost: null, decrease: null },
  { slug: 'gentle', label: 'Gentle', boost: 'Sp. Def', decrease: 'Defense' },
  { slug: 'hardy', label: 'Hardy', boost: null, decrease: null },
  { slug: 'hasty', label: 'Hasty', boost: 'Speed', decrease: 'Defense' },
  { slug: 'impish', label: 'Impish', boost: 'Defense', decrease: 'Sp. Atk' },
  { slug: 'jolly', label: 'Jolly', boost: 'Speed', decrease: 'Sp. Atk' },
  { slug: 'lax', label: 'Lax', boost: 'Defense', decrease: 'Sp. Def' },
  { slug: 'lonely', label: 'Lonely', boost: 'Attack', decrease: 'Defense' },
  { slug: 'mild', label: 'Mild', boost: 'Sp. Atk', decrease: 'Defense' },
  { slug: 'modest', label: 'Modest', boost: 'Sp. Atk', decrease: 'Attack' },
  { slug: 'naive', label: 'Naive', boost: 'Speed', decrease: 'Sp. Def' },
  { slug: 'naughty', label: 'Naughty', boost: 'Attack', decrease: 'Sp. Def' },
  { slug: 'quiet', label: 'Quiet', boost: 'Sp. Atk', decrease: 'Speed' },
  { slug: 'quirky', label: 'Quirky', boost: null, decrease: null },
  { slug: 'rash', label: 'Rash', boost: 'Sp. Atk', decrease: 'Sp. Def' },
  { slug: 'relaxed', label: 'Relaxed', boost: 'Defense', decrease: 'Speed' },
  { slug: 'sassy', label: 'Sassy', boost: 'Sp. Def', decrease: 'Speed' },
  { slug: 'serious', label: 'Serious', boost: null, decrease: null },
  { slug: 'timid', label: 'Timid', boost: 'Speed', decrease: 'Attack' },
];

// A nature's modifier for a given (canonical) stat: 1.1 if the nature boosts
// it, 0.9 if it lowers it, 1.0 otherwise. `statKey` is the canonical name
// (attack / defense / special-attack / special-defense / speed).
const STAT_FROM_NATURE: Record<string, string> = {
  'Attack': 'attack',
  'Defense': 'defense',
  'Sp. Atk': 'special-attack',
  'Sp. Def': 'special-defense',
  'Speed': 'speed',
};

export function natureMod(natureSlug: string | null | undefined, statKey: string): number {
  const n = NATURES.find((x) => x.slug === natureSlug);
  if (!n) return 1;
  if (n.boost && STAT_FROM_NATURE[n.boost] === statKey) return 1.1;
  if (n.decrease && STAT_FROM_NATURE[n.decrease] === statKey) return 0.9;
  return 1;
}

export function natureLabel(slug: string | null | undefined): string {
  return NATURES.find((n) => n.slug === slug)?.label || '';
}

// What a nature does, in words (same text as the backend's nature_list.json).
export function natureDesc(n: Nature): string {
  return n.boost && n.decrease
    ? `Raises ${n.boost} by 10% and lowers ${n.decrease} by 10%.`
    : 'Has no effect on any stat.';
}
