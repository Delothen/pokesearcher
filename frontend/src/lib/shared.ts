// Helpers shared by the Pokémon page and the comparison page (ported from the
// original site's pks-shared.js).

export function cap(s: string | null | undefined): string {
  s = String(s || '');
  return s.charAt(0).toUpperCase() + s.slice(1);
}

// The shiny variant of a 3D Pokémon HOME render: the normal HOME file
// (.../other/home/{id}.png) sits next to its shiny twin (.../other/home/shiny/{id}.png).
// Returns '' for anything that is not a HOME render, so callers can fall back
// to the normal sprite.
// "dragon-dance" -> "Dragon Dance"
export function prettyName(s: string | null | undefined): string {
  return String(s || '').split('-').map(cap).join(' ');
}

export function homeShinyUrl(sprite: string | null | undefined): string {
  if (!sprite) return '';
  const home = '/other/home/';
  const i = sprite.indexOf(home);
  if (i === -1) return '';
  return sprite.slice(0, i) + home + 'shiny/' + sprite.slice(i + home.length);
}

// Priority bracket as players write it: +1, 0, -6.
export function fmtPriority(p: number | null | undefined): string {
  const n = Number(p) || 0;
  return n > 0 ? '+' + n : String(n);
}

// A stat's total with IVs, EVs and (a) nature applied, at a given level.
// `statKey` is the canonical name (hp / attack / defense / special-attack /
// special-defense / speed). Non-HP:
//   floor((2·base + IV + floor(EV/4)) · nature + 5) · level / 100
// HP uses the Gen 8+ formula (the +5 is replaced by +level, and a flat +10
// is added; HP is never affected by a nature):
//   floor((2·base + IV + floor(EV/4) + level) · level / 100) + 10
// A null / unknown nature is neutral (no modifier).
export function finalStat(
  base: number,
  iv: number,
  ev: number,
  level: number,
  statKey: string,
  natureMod = 1,
): number {
  const core = 2 * base + iv + Math.floor(ev / 4);
  if (statKey === 'hp') {
    return Math.floor(((core + level) * level) / 100) + 10;
  }
  return Math.floor(((core * natureMod) + 5) * level / 100);
}

export interface MoveMeta {
  type?: string;
  category?: string;
  power?: number | null;
  accuracy?: number | null;
  priority?: number | null;
  pp?: number | null;
}

// Damage taken from each attacking type, as a class name for the multiplier.
export function tcClass(m: number): string {
  if (m === 1) return 'tc-1';
  if (m === 0) return 'tc-0';
  if (m > 1) return m >= 4 ? 'tc-x4' : 'tc-x2';
  return m <= 0.25 ? 'tc-q' : 'tc-h';
}

export function multLabel(m: number): string {
  if (m === 0) return '0';
  if (m === 0.25) return '¼';
  if (m === 0.5) return '½';
  return String(m);
}

// Every game, newest first (same order as the backend's VERSION_GROUPS).
export const GAME_ORDER = [
  'champions', 'legends-za', 'scarlet-violet', 'legends-arceus',
  'brilliant-diamond-shining-pearl', 'sword-shield',
  'lets-go-pikachu-lets-go-eevee', 'ultra-sun-ultra-moon', 'sun-moon',
  'omega-ruby-alpha-sapphire', 'x-y', 'black-2-white-2', 'black-white',
  'heartgold-soulsilver', 'platinum', 'diamond-pearl', 'emerald',
  'firered-leafgreen', 'ruby-sapphire', 'crystal',
  'gold-silver', 'yellow', 'red-blue',
];

// Which generation each game is in (from the backend's GEN_SET_MAP, plus
// Champions which sits in generation-ix). Used to grey out evolution forms
// and hide abilities that postdate the selected game.
export const GAME_GEN: Record<string, number> = {
  'champions': 9, 'legends-za': 9, 'scarlet-violet': 9,
  'legends-arceus': 8, 'brilliant-diamond-shining-pearl': 8, 'sword-shield': 8,
  'lets-go-pikachu-lets-go-eevee': 7, 'ultra-sun-ultra-moon': 7, 'sun-moon': 7,
  'omega-ruby-alpha-sapphire': 6, 'x-y': 6,
  'black-2-white-2': 5, 'black-white': 5,
  'heartgold-soulsilver': 4, 'platinum': 4, 'diamond-pearl': 4,
  'emerald': 3, 'firered-leafgreen': 3, 'ruby-sapphire': 3,
  'crystal': 2, 'gold-silver': 2,
  'yellow': 1, 'red-blue': 1,
};

// Generation I has no shiny Pokémon, so its games get no Shiny button.
export function gameHasShiny(game?: string): boolean {
  return !game || GAME_GEN[game] !== 1;
}

// ---- Page memory: remember the selected game / form / tab / dynamax so a
// refresh restores them. Stored in sessionStorage, NOT the URL hash — writing
// the hash via history.replaceState bypasses React Router, which only learns of
// URL changes through its own navigate / popstate. The router's internal
// location then desyncs from the address bar, and a later navigation (e.g.
// Mew -> Moves) commits against the stale location and the page fails to
// re-render. sessionStorage has no such coupling to the router. (Sharing a
// specific game already rides the `?game=` query param, so the hash was only
// ever a refresh-persistence vehicle.)
export const pageMemory = {
  get(key: string): string {
    try {
      return sessionStorage.getItem('pks-' + key) || '';
    } catch {
      return '';
    }
  },
  set(key: string, value: string) {
    try {
      if (value) sessionStorage.setItem('pks-' + key, value);
      else sessionStorage.removeItem('pks-' + key);
    } catch {
      /* ignore */
    }
  },
};

// A sprite that fails to load: try the next candidate URL (the official
// artwork, then the 2D sprite), then give up quietly.
export function spriteChain(img: HTMLImageElement, alts: string | undefined) {
  const rest = String(alts || '').split(' ').filter(Boolean);
  // walk the whole list, one URL per failure (it used to retry the first one)
  const i = Number(img.dataset.chainI || 0);
  const next = rest[i];
  if (!next) { img.onerror = null; return; }
  img.dataset.chainI = String(i + 1);
  img.classList.toggle('smooth', /\/other\//.test(next));
  img.src = next;
}

// With Shiny on, the HOME / artwork / 2D sprite URLs of a form or evolution
// button become their shiny versions; the normal URLs stay as fallbacks for
// forms that have no shiny image.
export function shinySprite(
  src: string | undefined,
  alts: string | undefined,
  shiny: boolean | undefined,
): { src: string | undefined; alts: string } {
  if (!shiny || !src) return { src, alts: alts || '' };
  const sh = (u: string) =>
    u
      .replace(/\/other\/(home|official-artwork)\/(?!shiny\/)/, '/other/$1/shiny/')
      .replace(/\/sprites\/pokemon\/(?=[\w-]+\.png)/, '/sprites/pokemon/shiny/');
  const list = [src, ...String(alts || '').split(' ').filter(Boolean)];
  const out = [...list.map(sh), ...list].filter((u, i, a) => a.indexOf(u) === i);
  return { src: out[0], alts: out.slice(1).join(' ') };
}

// Species whose Male / Female are separate Pokémon records (different
// abilities / moves). `other` is the record the gender button switches to.
export function genderForm(
  name: string,
): { female: boolean; other: string } | null {
  const m = /^(meowstic|indeedee|basculegion)(?:-(male|female))?$/.exec(
    (name || '').toLowerCase(),
  );
  if (!m) return null;
  const female = m[2] === 'female';
  return { female, other: m[1] + (female ? '-male' : '-female') };
}
