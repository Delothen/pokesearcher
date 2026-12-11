// Adds the games the server found on PokeAPI after this build (see
// backend/pokedex/games.json handling in api.py and scripts/sync_games.py) to
// every game list in the app, so a new game needs no front-end edit. Call
// once before the first render. Failure is silent: the built-in games stay.
import { api } from '../api/client';
import { GAME_OPTIONS, GAME_GEN as TEAM_GAME_GEN, ANYTHING_GOES } from './games';
import { GAME_ORDER, GAME_GEN } from './shared';
import { addGameKey } from './teamDict';

// Where a game of generation `gen` goes in a newest-first list: before the
// first game of that generation or older, so a brand-new game lands first and
// an old one (Colosseum, XD, Red/Green) lands with its own generation.
function slot(keys: string[], gen: number): number {
  const i = keys.findIndex((k) => (GAME_GEN[k] ?? 9) <= gen);
  return i === -1 ? keys.length : i;
}

export async function loadAutoGames(): Promise<void> {
  try {
    const games = await api.autoGames();
    // the server sends newest first, so insert oldest first
    for (const g of [...games].reverse()) {
      if (GAME_ORDER.includes(g.key)) continue;
      const gen = g.gen ?? 9;
      GAME_ORDER.splice(slot(GAME_ORDER, gen), 0, g.key);
      const keys = GAME_OPTIONS
        .filter((o) => o.key !== ANYTHING_GOES)
        .map((o) => o.key);
      const first = GAME_OPTIONS.findIndex((o) => o.key === ANYTHING_GOES) + 1;
      GAME_OPTIONS.splice(first + slot(keys, gen), 0, { key: g.key, label: g.label });
      GAME_GEN[g.key] = gen;
      TEAM_GAME_GEN[g.key] = gen;
      addGameKey(g.key);
    }
  } catch {
    /* keep the built-in games */
  }
}
