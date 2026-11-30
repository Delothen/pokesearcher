// The "last search" feature (§30): remember the most recent thing the user
// looked up so they can jump straight back to it.
//
// The kind is one of the search-page kinds (pokemon, move, ability, item,
// nature, sprite) and the name is the term they searched. Signed-in users
// keep it server-side (it survives across sessions/devices); anonymous
// visitors keep it in localStorage, so it behaves the same way but stays in
// this browser (it does not follow them to another browser or device).
//
// The storage key lives here (not in pageMemory) because pageMemory is the
// game/form/tab/dynamax memory and has a `pks-` prefix; the last search is its
// own little thing and wants its own key.

export interface LastSearch {
  kind: string;
  name: string;
}

const KEY = 'pks-last-search';

// One entry per tab: {kind: name}. Every tab remembers its own last search.
// (An old single {kind, name} value is still understood.)
export type LastSearches = Record<string, string>;

export function readLastSearches(): LastSearches {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    if (typeof parsed.kind === 'string' && typeof parsed.name === 'string') {
      return parsed.kind && parsed.name ? { [parsed.kind]: parsed.name } : {};
    }
    const out: LastSearches = {};
    for (const [k, v] of Object.entries(parsed)) {
      if (typeof v === 'string' && v) out[k] = v;
    }
    return out;
  } catch {
    return {};
  }
}

export function writeLastSearches(m: LastSearches): void {
  try {
    if (!Object.keys(m).length) {
      localStorage.removeItem(KEY);
      return;
    }
    localStorage.setItem(KEY, JSON.stringify(m));
  } catch {
    /* localStorage can be unavailable (private mode); the feature just
       degrades to "no last search", which is fine. */
  }
}

// The route a given search kind + name should jump to when the user clicks the
// "Last" chip. This is what makes the chip a one-click jump back to the exact
// page they were on.
export function lastSearchRoute(s: LastSearch): string {
  if (!s.kind || !s.name) return '';
  const q = encodeURIComponent(s.name);
  switch (s.kind) {
    case 'move':
      return '/moves?q=' + q;
    case 'ability':
      return '/abilities?q=' + q;
    case 'item':
      return '/items?q=' + q;
    case 'nature':
      return '/natures?q=' + q;
    case 'sprite':
      return '/sprites?q=' + q;
    case 'compare': {
      const c = parseCompareName(s.name);
      return (
        '/compare?' +
        (c.mode === 'pokemon' ? '' : 'mode=' + c.mode + '&') +
        'a=' + encodeURIComponent(c.a) + '&b=' + encodeURIComponent(c.b)
      );
    }
    case 'pokemon':
    default:
      return '/search?q=' + q;
  }
}

// A short, human label for the kind ("Pokémon", "Move", …) used in the chip.
export function lastSearchKindLabel(kind: string): string {
  switch (kind) {
    case 'move':
      return 'move';
    case 'ability':
      return 'ability';
    case 'item':
      return 'item';
    case 'nature':
      return 'nature';
    case 'sprite':
      return 'sprite';
    case 'compare':
      return 'comparison';
    case 'pokemon':
    default:
      return 'Pokémon';
  }
}

// ---- Compare page ---------------------------------------------------------
// A comparison is stored as "<mode>:<a>~<b>" (the same shape as a compare
// favourite), so the chip can rebuild the exact /compare URL.
export function compareLastName(mode: string, a: string, b: string): string {
  return mode + ':' + a + '~' + b;
}

export function parseCompareName(name: string): { mode: string; a: string; b: string } {
  const i = name.indexOf(':');
  const mode = i === -1 ? 'pokemon' : name.slice(0, i);
  const [a, b] = (i === -1 ? name : name.slice(i + 1)).split('~');
  return { mode, a: a || '', b: b || '' };
}

// The comparison on screen, kept for the browser session so coming back to the
// Compare tab (or refreshing) shows it again.
const CMP_KEY = 'pks-compare';

export function readCompare(): { mode: string; a: string; b: string } | null {
  try {
    const raw = sessionStorage.getItem(CMP_KEY);
    if (!raw) return null;
    const c = JSON.parse(raw);
    return c && c.a && c.b ? { mode: c.mode || 'pokemon', a: c.a, b: c.b } : null;
  } catch {
    return null;
  }
}

export function writeCompare(c: { mode: string; a: string; b: string } | null): void {
  try {
    if (!c) sessionStorage.removeItem(CMP_KEY);
    else sessionStorage.setItem(CMP_KEY, JSON.stringify(c));
  } catch {
    /* storage unavailable: nothing to restore, which is fine */
  }
}
