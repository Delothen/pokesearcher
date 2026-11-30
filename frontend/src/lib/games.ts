// Every game the team builder can be set to (newest first), plus its
// generation. The empty string is "None": the most recent sprite and data
// from any game.
// "Anything goes": a free-for-all mode. Any Pokémon can learn any move, a
// species can be on the team more than once, and form items are not
// auto-equipped. It is not a real game, so it has no generation and no
// per-game data filters.
export const ANYTHING_GOES = 'anything-goes';

export const GAME_OPTIONS: { key: string; label: string }[] = [
  { key: ANYTHING_GOES, label: 'Anything goes' },
  { key: 'champions', label: 'Pokémon Champions' },
  { key: 'legends-za', label: 'Legends Z-A' },
  { key: 'scarlet-violet', label: 'Scarlet / Violet' },
  { key: 'legends-arceus', label: 'Legends Arceus' },
  { key: 'brilliant-diamond-shining-pearl', label: 'BDSP' },
  { key: 'sword-shield', label: 'Sword / Shield' },
  { key: 'lets-go-pikachu-lets-go-eevee', label: "Let's Go" },
  { key: 'ultra-sun-ultra-moon', label: 'Ultra Sun / Ultra Moon' },
  { key: 'sun-moon', label: 'Sun / Moon' },
  { key: 'omega-ruby-alpha-sapphire', label: 'ORAS' },
  { key: 'x-y', label: 'X / Y' },
  { key: 'black-2-white-2', label: 'BW2' },
  { key: 'black-white', label: 'Black / White' },
  { key: 'heartgold-soulsilver', label: 'HGSS' },
  { key: 'platinum', label: 'Platinum' },
  { key: 'diamond-pearl', label: 'Diamond / Pearl' },
  { key: 'emerald', label: 'Emerald' },
  { key: 'firered-leafgreen', label: 'FireRed / LeafGreen' },
  { key: 'ruby-sapphire', label: 'Ruby / Sapphire' },
  { key: 'crystal', label: 'Crystal' },
  { key: 'gold-silver', label: 'Gold / Silver' },
  { key: 'yellow', label: 'Yellow' },
  { key: 'red-blue', label: 'Red / Blue' },
];

export const GAME_GEN: Record<string, number> = {
  'red-blue': 1, 'yellow': 1,
  'gold-silver': 2, 'crystal': 2,
  'ruby-sapphire': 3, 'emerald': 3, 'firered-leafgreen': 3,
  'diamond-pearl': 4, 'platinum': 4, 'heartgold-soulsilver': 4,
  'black-white': 5, 'black-2-white-2': 5,
  'x-y': 6, 'omega-ruby-alpha-sapphire': 6,
  'sun-moon': 7, 'ultra-sun-ultra-moon': 7,
  'lets-go-pikachu-lets-go-eevee': 7,
  'sword-shield': 8, 'brilliant-diamond-shining-pearl': 8,
  'legends-arceus': 8,
  'scarlet-violet': 9, 'legends-za': 9, 'champions': 9,
};

export function gameLabel(key: string): string {
  const hit = GAME_OPTIONS.find((g) => g.key === key);
  if (hit) return hit.label;
  // Unknown key: space-joined and capitalised rather than the raw slug.
  return key.split('-').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
}

// What to show in "Where to find it" when a Pokémon has no wild location in
// the selected game: how it can be brought into that game instead.
// Pokémon HOME works with Sword/Shield and every newer game (Let's Go cannot
// receive from HOME, only Meltan / Melmetal from Pokémon GO). The 3DS games
// (Gen 6-7) take Pokémon from Pokémon Bank. Gen 5 takes them from Gen 4 via
// Poké Transfer; Gen 4 from Gen 3 via Pal Park. Poké Transporter only moves
// Gen 1-2 Virtual Console and Gen 5 Pokémon OUT to Pokémon Bank.
export function transferNote(game: string, speciesSlug: string): string {
  const gen = GAME_GEN[game];
  if (game === 'lets-go-pikachu-lets-go-eevee') {
    return /^(meltan|melmetal)/.test(speciesSlug)
      ? 'Send from Pokémon GO.'
      : 'Cannot be transferred into this game.';
  }
  if (game === 'champions' || (gen !== undefined && gen >= 8)) {
    return 'Can be moved into the game from Pokémon HOME.';
  }
  if (gen === 6 || gen === 7) return 'Can be moved into the game from Pokémon Bank.';
  if (gen === 5) return 'Can be moved into the game from a Gen 4 game with Poké Transfer.';
  if (gen === 4) return 'Can be moved into the game from a Gen 3 game with Pal Park.';
  if (gen === 1 || gen === 2) {
    return 'Cannot be transferred into this game. Poké Transporter can only move Pokémon out of it, to Pokémon Bank.';
  }
  return 'Cannot be transferred into this game.';
}

// The longest game name in the Game dropdown: the dropdown is always this wide.
export const WIDEST_GAME_LABEL = 'Ultra Sun / Ultra Moon';
