// Adds the games the server found on PokeAPI after this build (see
// backend/pokedex/games.json handling in api.py and scripts/sync_games.py) to
// every game list in the app, so a new game needs no front-end edit. Call
// once before the first render. Failure is silent: the built-in games stay.
import { api } from '../api/client';
import { GAME_OPTIONS, GAME_GEN as TEAM_GAME_GEN, ANYTHING_GOES } from './games';
import { GAME_ORDER, GAME_GEN } from './shared';
import { addGameKey } from './teamDict';

export async function loadAutoGames(): Promise<void> {
  try {
    const games = await api.autoGames();
    // newest first, so insert in reverse at the front of each list
    for (const g of [...games].reverse()) {
      if (GAME_ORDER.includes(g.key)) continue;
      GAME_ORDER.unshift(g.key);
      const at = GAME_OPTIONS.findIndex((o) => o.key === ANYTHING_GOES) + 1;
      GAME_OPTIONS.splice(at, 0, { key: g.key, label: g.label });
      GAME_GEN[g.key] = g.gen;
      TEAM_GAME_GEN[g.key] = g.gen;
      addGameKey(g.key);
    }
  } catch {
    /* keep the built-in games */
  }
}
