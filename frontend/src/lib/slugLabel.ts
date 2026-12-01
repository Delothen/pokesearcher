// Turn a raw identifier slug (the lowercase, hyphen-separated form a search
// box stores and submits) into a human-readable label for the suggestion
// dropdown, the search field and any page title. The slug is kept as the
// submitted value — this is display-only.
//
//   `ability-shield`          → "Ability Shield"
//   `acid-downpour--physical` → "Acid Downpour (Physical)"
//   `pikachu-belle`           → "Pikachu (Belle)"
//   `zygarde-10`              → "Zygarde (10%)"
//   `butterfree-gmax`         → "Gigantamax Butterfree"
//   `absol-mega-z`            → "Mega Absol Z"
//   `tatsugiri-curly`         → "Tatsugiri (Curly)"
//   `pikachu`                 → "Pikachu"
//
// `kind` disambiguates a bare `word-word` slug: for a Pokémon it reads as a
// base name plus a form (or a Gigantamax / Primal / Eternamax / Mega), for a
// move / ability / item it reads as a plain multi-word name (space-joined).

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

// Trailing tokens that classify a move / item / level rather than naming the
// thing — stripped from the name and shown in parentheses instead.
const CLASS_TOKENS = new Set([
  // damage classes
  'physical', 'special', 'status',
  // types
  'normal', 'fire', 'water', 'electric', 'grass', 'ice', 'fighting', 'poison',
  'ground', 'flying', 'psychic', 'bug', 'rock', 'ghost', 'dragon', 'dark',
  'steel', 'fairy',
  // level / method markers
  'level', 'tm', 'tr', 'egg', 'move',
]);

const TYPE_TOKENS = new Set([
  'normal', 'fire', 'water', 'electric', 'grass', 'ice', 'fighting', 'poison',
  'ground', 'flying', 'psychic', 'bug', 'rock', 'ghost', 'dragon', 'dark',
  'steel', 'fairy',
]);

function words(s: string): string[] {
  return s.split('-').filter(Boolean);
}

export type SlugKind = 'pokemon' | 'move' | 'ability' | 'item';

// The display name of a Pokémon slug, with no dashes between the words —
// matching how the form trees and form buttons label their nodes:
//
//   `tatsugiri-curly`      → "Tatsugiri (Curly)"
//   `toxtricity-low-key`   → "Toxtricity (Low Key)"
//   `aegislash-blade`      → "Aegislash (Blade)"
//   `butterfree-gmax`      → "Gigantamax Butterfree"
//   `absol-mega-z`         → "Mega Absol Z"
//   `charizard-mega-x`     → "Mega Charizard X"
//   `tatsugiri-curly-mega` → "Mega Tatsugiri (Curly)"
//   `rayquaza-primal`      → "Primal Rayquaza"
//   `eternatus-eternamax`  → "Eternamax Eternatus"
//   `zygarde-10`           → "Zygarde (10%)"
//   `pikachu`              → "Pikachu"
// Ogerpon is named by the mask it wears (PokeAPI names them by the item);
// the base form is the Teal Mask.
const OGERPON_FORMS: Record<string, string> = {
  'ogerpon': 'Ogerpon (Teal Mask)',
  'ogerpon-wellspring-mask': 'Ogerpon (Wellspring Mask)',
  'ogerpon-hearthflame-mask': 'Ogerpon (Hearthflame Mask)',
  'ogerpon-cornerstone-mask': 'Ogerpon (Cornerstone Mask)',
};

// Terapagos' three forms, matching the form tree's naming (form in parens).
const TERAPAGOS_FORMS: Record<string, string> = {
  'terapagos': 'Terapagos',
  'terapagos-terastal': 'Terapagos (Terastal)',
  'terapagos-stellar': 'Terapagos (Stellar)',
};

// Necrozma's fused forms, named with the form in parentheses.
const NECROZMA_FORMS: Record<string, string> = {
  'cherrim': 'Cherrim (Overcast)',
  'cherrim-overcast': 'Cherrim (Overcast)',
  'necrozma-dusk': 'Necrozma (Dusk Mane)',
  'necrozma-dawn': 'Necrozma (Dawn Wings)',
  'necrozma-ultra': 'Ultra Necrozma',
};

// The Let's Go partner Pokémon (the only Pikachu / Eevee in those games).
const PARTNER_FORMS: Record<string, string> = {
  'pikachu-starter': "Pikachu (Let's Go Partner)",
  'eevee-starter': "Eevee (Let's Go Partner)",
};

// Unown's two symbol forms.
const UNOWN_FORMS: Record<string, string> = {
  'unown-exclamation': 'Unown (!)',
  'unown-question': 'Unown (?)',
};

// Alcremie's 63 looks: cream + Sweet, with the Gigantamax form's own prefix.
//   `alcremie-ruby-cream-love-sweet`      → "Alcremie (Ruby Cream, Love Sweet)"
//   `alcremie-gmax-ruby-cream-love-sweet` → "Gigantamax Alcremie (Ruby Cream, Love Sweet)"
const ALCREMIE_FORM =
  /^alcremie-(gmax-)?((?:vanilla|ruby|matcha|mint|lemon|salted|caramel|rainbow)-(?:cream|swirl))-([a-z]+)-sweet$/;

export function pokemonDisplayName(slug: string): string {
  const raw = (slug || '').trim();
  if (!raw) return raw;
  const alc = ALCREMIE_FORM.exec(raw);
  if (alc) {
    const look = alc[2].split('-').map(cap).join(' ');
    return (
      (alc[1] ? 'Gigantamax ' : '') +
      'Alcremie (' + look + ', ' + cap(alc[3]) + ' Sweet)'
    );
  }
  if (raw in UNOWN_FORMS) return UNOWN_FORMS[raw];
  if (raw in PARTNER_FORMS) return PARTNER_FORMS[raw];
  if (raw in OGERPON_FORMS) return OGERPON_FORMS[raw];
  if (raw in TERAPAGOS_FORMS) return TERAPAGOS_FORMS[raw];
  if (raw in NECROZMA_FORMS) return NECROZMA_FORMS[raw];
  const w = words(raw);
  if (w.length <= 1) return cap(raw);

  // `butterfree-gmax` → "Gigantamax Butterfree" (the Gmax is a prefix, not a
  // form in parentheses); a Mega on top of a Gigantamax keeps the form in
  // parentheses: `butterfree-gmax-mega` → "Mega Butterfree (Gigantamax)".
  if (w[1] === 'gmax' || w[0] === 'gmax') {
    const base = cap(w[0]);
    const rest = w.slice(2);
    if (rest.length === 0) return 'Gigantamax ' + base;
    if (rest[rest.length - 1] === 'mega') {
      const form = rest.slice(0, -1).map(cap).join(' ');
      return 'Mega ' + base + (form ? ' (' + form + ')' : '') + ' (Gigantamax)';
    }
    return 'Gigantamax ' + base + ' ' + rest.map(cap).join(' ');
  }

  // Magearna's second form is named by its colour: `magearna-original` →
  // "Magearna (Original Color)", `magearna-original-mega` →
  // "Mega Magearna (Original Color)".
  if (w[0] === 'magearna' && w[1] === 'original') {
    return (w[2] === 'mega' ? 'Mega ' : '') + 'Magearna (Original Color)';
  }

  // `absol-mega-z` → "Mega Absol Z"; `charizard-mega-x` → "Mega Charizard X";
  // `charizard-mega` → "Mega Charizard".
  if (w[1] === 'mega') {
    const base = cap(w[0]);
    const rest = w.slice(2);
    if (rest.length === 0) return 'Mega ' + base;
    const variant = rest.map((x) => x.toUpperCase()).join(' ');
    return 'Mega ' + base + ' ' + variant;
  }

  // A trailing mega: `tatsugiri-curly-mega` → "Mega Tatsugiri (Curly)".
  if (w[w.length - 1] === 'mega') {
    const base = cap(w[0]);
    const form = w.slice(1, -1).map(cap).join(' ');
    return 'Mega ' + base + (form ? ' (' + form + ')' : '');
  }

  // `rayquaza-primal` → "Primal Rayquaza".
  if (w[1] === 'primal') return 'Primal ' + cap(w[0]);

  // `eternatus-eternamax` → "Eternamax Eternatus".
  if (w[1] === 'eternamax') return 'Eternamax ' + cap(w[0]);

  // `zygarde-10` / `zygarde-50` → "Zygarde (10%)" / "Zygarde (50%)".
  // `zygarde-10-power-construct` → "Zygarde (10% Power Construct)".
  if (w[0] === 'zygarde' && /^\d+$/.test(w[1])) {
    const extra = w.slice(2).map(cap).join(' ');
    return 'Zygarde (' + w[1] + '%' + (extra ? ' ' + extra : '') + ')';
  }

  // base + form: `tatsugiri-curly` → "Tatsugiri (Curly)".
  const base = cap(w[0]);
  const form = w.slice(1).map(cap).join(' ');
  return form ? base + ' (' + form + ')' : base;
}

export function slugLabel(slug: string, kind: SlugKind = 'pokemon'): string {
  const raw = (slug || '').trim();
  if (!raw) return raw;

  // Ogerpon's base form is a single word, so name it by its mask here before
  // the one-word shortcut below turns it into plain "Ogerpon".
  if (kind === 'pokemon' && raw in OGERPON_FORMS) return OGERPON_FORMS[raw];
  if (kind === 'pokemon' && raw in PARTNER_FORMS) return PARTNER_FORMS[raw];

  // `--` split: base name + a classification in parentheses
  // (e.g. `acid-downpour--physical` → "Acid Downpour (Physical)").
  if (raw.includes('--')) {
    const [base, ...rest] = raw.split('--');
    const b = words(base);
    const name = b.map(cap).join(' ');
    if (rest.length) return name + ' (' + rest.map(cap).join(' ') + ')';
    return name;
  }

  const w = words(raw);
  if (w.length === 0) return raw;
  if (w.length === 1) return cap(w[0]);

  const last = w[w.length - 1].toLowerCase();

  // A trailing number is a level / percentage (e.g. `zygarde-50` →
  // "Zygarde (50%)").
  if (/^\d+$/.test(last))
    return w.slice(0, -1).map(cap).join(' ') + ' (' + last + '%)';

  // A trailing classification token moves into parentheses. A type word at
  // the end of a move / ability / item is part of its name (Mystic Water,
  // Muddy Water, Flash Fire), so only a Pokémon form treats it as a class.
  if (CLASS_TOKENS.has(last) && !(kind !== 'pokemon' && TYPE_TOKENS.has(last))) {
    const name = w.slice(0, -1);
    if (name.length)
      return name.map(cap).join(' ') + ' (' + cap(last) + ')';
    return cap(last);
  }

  // A bare `word-word` (or longer) slug: a Pokémon form in the display
  // naming with the form in parentheses ("Tatsugiri (Curly)"), or a plain
  // multi-word name for a move / ability / item (space-joined).
  if (kind === 'pokemon') return pokemonDisplayName(raw);
  return w.map(cap).join(' ');
}
