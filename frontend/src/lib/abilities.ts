// The ability special cases shared by the Pokémon page and the Compare page
// (ported from the original site's inline scripts): which games have no
// abilities at all, and the passive effects Legends Z-A uses instead.

interface PassiveAbility {
  name: string;
  effect: string;
  // A short note shown beside the name (e.g. where a demo-gift ability comes
  // from). Absent for plain passives.
  note?: string;
}

const ZA_SWORD: PassiveAbility = {
  name: 'Sacred Sword Boost',
  effect: 'Use Sacred Sword: raises both Attack and Special Attack',
};
const ZA_COMMANDER: PassiveAbility = {
  name: 'Commander',
  effect:
    'If you have both Dondozo and Tatsugiri in your team, when you send out ' +
    'Dondozo, Tatsugiri will activate as well and be swallowed by Dondozo to ' +
    'become its commander. All stats raised for rest of the battle. Dondozo ' +
    'cannot switch out',
};

// Keyed by the base name (the part before the first '-'). `form`, when
// present, limits the entry to forms whose full name matches it.
const ZA_PASSIVE: Record<string, PassiveAbility & { form?: RegExp }> = {
  raichu: {
    form: /^raichu-mega-x$/,
    name: 'Volt Tackle Boost',
    effect:
      'Use Volt Tackle: when Mega Raichu uses Volt Tackle, its Attack raises',
  },
  cobalion: ZA_SWORD,
  terrakion: ZA_SWORD,
  virizion: ZA_SWORD,
  keldeo: ZA_SWORD,
  aegislash: {
    name: 'Stance Change',
    effect:
      'Changes to Blade Forme when it uses an attacking move. Reverts to ' +
      'Shield Forme when it uses King\'s Shield',
  },
  mimikyu: {
    name: 'Disguise',
    effect:
      'Send Mimikyu out in battle with no damage: prevents the first batch ' +
      'of damage from being done to Mimikyu',
  },
  morpeko: {
    name: 'Hunger Switch',
    effect: 'Changes form and type of Aura Wheel after each time Aura Wheel is used',
  },
  zygarde: {
    form: /^zygarde(?!-mega)/,
    name: 'Power Construct',
    effect: 'Changes Zygarde to its Complete Forme when its HP drops below half',
  },
  dondozo: ZA_COMMANDER,
  tatsugiri: { ...ZA_COMMANDER, form: /^tatsugiri(?!.*-mega)/ },
};

// The passive effect a form gets in Legends Z-A, or null.
export function zaPassive(formName: string): PassiveAbility | null {
  const n = String(formName || '').toLowerCase();
  const p = ZA_PASSIVE[n.split('-')[0]];
  return p && (!p.form || p.form.test(n)) ? p : null;
}

// Battle Bond is only on the Sun / Moon demo-gift Greninja, so it is not in
// the species record the page reads. Show it as a passive row, with a note
// saying where it comes from, on the base Greninja (not on its forms).
const BATTLE_BOND: PassiveAbility = {
  name: 'Battle Bond',
  note: 'Only available on the Sun / Moon demo-gift Greninja',
  effect:
    'Transforms this Pokémon into its Battle-Bond form after it faints an ' +
    'opponent. Water Shuriken is then a 20-power move that always hits three ' +
    'times. It cannot be copied or replaced.',
};

export function demoGiftAbility(formName: string): PassiveAbility | null {
  return String(formName || '').toLowerCase() === 'greninja'
    ? BATTLE_BOND
    : null;
}

// No abilities in Legends Z-A (it has passives instead), nor in Legends
// Arceus (except Arceus, Cherrim and Regigigas, all forms).
export function noAbilitiesFor(gen: string, formName: string): boolean {
  if (gen === 'legends-za') return true;
  if (gen === 'lets-go-pikachu-lets-go-eevee') return true;
  if (gen === 'legends-arceus') {
    return !/^(arceus|cherrim|regigigas)(?![a-z])/i.test(String(formName || ''));
  }
  return false;
}
