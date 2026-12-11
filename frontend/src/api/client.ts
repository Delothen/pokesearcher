// A small fetch wrapper for the Django REST API. All calls are same-origin
// (the SPA is served by the same Django app in production, and in dev the
// Vite proxy forwards /api to the Django dev server), so the session cookie
// is sent automatically and no CORS is involved.

import type { MoveMeta } from '../lib/shared';
import type { EvolutionTree } from '../components/EvolutionTree';

function getCsrfToken(): string {
  const m = document.cookie
    .split('; ')
    .find((row) => row.startsWith('csrftoken='));
  return m ? decodeURIComponent(m.split('=').slice(1).join('=')) : '';
}

// A request that never answers (a worker stuck behind a busy queue, a slow
// first-load) would leave the page on its "Loading…" spinner forever. Abort
// one after this long so the page shows its empty / error state and can be
// retried, instead of freezing. Same-origin requests answer in milliseconds,
// so this is a safety net, not a real deadline.
const REQUEST_TIMEOUT_MS = 20000;

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  const { method = 'GET', body } = options;
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  // SessionAuthentication enforces CSRF on unsafe methods.
  if (method !== 'GET') {
    const t = getCsrfToken();
    if (t) headers['X-CSRFToken'] = t;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch('/api' + path, {
      method,
      credentials: 'same-origin',
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') {
      const err = new Error('Request timed out') as Error & { status: number };
      err.status = 0;
      throw err;
    }
    throw e;
  } finally {
    clearTimeout(timer);
  }
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (res.status >= 500 && res.status !== 503) alert('Server error. Please try again.');
  if (!res.ok) {
    const err = new Error('Request failed: ' + res.status) as Error & {
      data?: unknown; status: number;
    };
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data as T;
}

function qs(params: Record<string, string>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v) p.set(k, v);
  }
  const s = p.toString();
  return s ? '?' + s : '';
}

// Reference data (lists, details) never changes while the app is open, so each
// GET is made once per key and the promise is reused; a failure is dropped so
// the next call retries.
const _memo = new Map<string, Promise<unknown>>();
function cached<T>(key: string, fn: () => Promise<T>): Promise<T> {
  let p = _memo.get(key) as Promise<T> | undefined;
  if (!p) {
    p = fn().catch((e) => {
      _memo.delete(key);
      throw e;
    });
    _memo.set(key, p);
  }
  return p;
}

export const api = {
  // Games added automatically on the server (scripts/sync_games.py).
  autoGames: () =>
    request<{ key: string; label: string; gen: number }[]>('/games/'),
  // Account
  // Ask the server to set the csrftoken cookie. SessionAuthentication enforces
  // CSRF on the state-changing calls below, but this is a pure JSON API so
  // Django never renders {% csrf_token %} on its own — the SPA fetches this
  // once on load to get the token it sends back in X-CSRFToken.
  csrf: () => request<{ ok: boolean }>('/csrf/'),
  me: () =>
    request<{
      is_authenticated: boolean; username?: string; email?: string;
      avatar?: string;
    }>('/me/'),
  // The "last search" feature (§30). GET is open to anyone (anonymous gets an
  // empty search); POST requires a login and records the most recent search on
  // the account. Anonymous visitors keep theirs in sessionStorage on the
  // front end, so the POST is only ever called when signed in.
  getLastSearch: () =>
    request<{ kind: string; name: string; searches?: Record<string, string> }>(
      '/me/last-search/'),
  setLastSearch: (kind: string, name: string) =>
    request<{ kind: string; name: string; searches?: Record<string, string> }>('/me/last-search/', {
      method: 'POST',
      body: { kind, name },
    }),
  // Set (or clear) the account's email address.
  updateEmail: (email: string) =>
    request<{ email: string }>('/me/email/', { method: 'POST', body: { email } }),
  // Change the password: the current one (proves it's the owner) plus the new
  // one, which the server checks against the letter/number/symbol rules.
  changePassword: (current: string, newpw: string) =>
    request<{ ok: boolean }>('/me/password/', {
      method: 'POST',
      body: { current, new: newpw },
    }),
  // Delete the account (and, with it, the user's teams + community posts).
  deleteAccount: () =>
    request<{ ok: boolean }>('/me/delete/', { method: 'POST' }),
  // Set the profile picture (a base64 data URL the front end builds by
  // resizing the chosen file), or remove it.
  // `avatar` is the small compressed copy (lists); `avatarLarge` the
  // high-quality one shown when the picture is opened.
  setAvatar: (avatar: string, avatarLarge?: string) =>
    request<{ ok: boolean; avatar: string }>('/me/avatar/', {
      method: 'POST',
      body: { avatar, avatar_large: avatarLarge || '' },
    }),
  // The full-size copy of your own picture / of a Community poster's.
  myAvatarLarge: () =>
    request<{ avatar: string }>('/me/avatar/'),
  communityTeamAvatar: (code: string) =>
    request<{ avatar: string }>('/community-teams/' + encodeURIComponent(code) + '/avatar/'),
  removeAvatar: () =>
    request<{ ok: boolean }>('/me/avatar/', { method: 'DELETE' }),
  register: (username: string, password: string, email?: string) =>
    request<{ username: string }>('/register/', {
      method: 'POST',
      body: { username, password, email },
    }),
  login: (username: string, password: string) =>
    request<{ username: string }>('/login/', {
      method: 'POST',
      body: { username, password },
    }),
  logout: () => request<{ ok: boolean }>('/logout/', { method: 'POST' }),
  updateUsername: (username: string) =>
    request<{ username: string }>('/me/username/', {
      method: 'POST',
      body: { username },
    }),

  // Lists
  pokemonList: () => cached('pokemon-list', () => request<PokemonEntry[]>('/pokemon-list/')),
  moveList: () => cached('move-list', () => request<string[]>('/move-list/')),
  abilityList: () => cached('ability-list', () => request<string[]>('/ability-list/')),
  natureList: () => cached('nature-list', () => request<string[]>('/nature-list/')),
  // `held`: only held battle items (the team builder's item picker).
  itemList: (held = false) =>
    cached('item-list' + held, () =>
      request<string[]>(held ? '/item-list/?held=1' : '/item-list/')),
  // {item name: one-line effect} for the item suggestions.
  itemEffects: () => cached('item-effects', () => request<Record<string, string>>('/item-effects/')),
  // {item name: [games it exists in]} for the game filter.
  itemGames: () => cached('item-games', () => request<Record<string, string[]>>('/item-games/')),
  // The item a form needs equipped (Mega Stone / Primal / Origin orb, a Key
  // Item for a fusion, an Arceus plate, …), or null.
  formItem: (form: string, game?: string) =>
    request<{ item: string | null }>(
      '/form-item/' + qs({ q: form, ...(game ? { game } : {}) }),
    ),

  // Filters
  filterData: (kind: string) =>
    cached('filter-' + kind, () =>
      request<Record<string, FilterEntry>>('/filter-data/' + qs({ kind }))),

  // Details
  pokemon: (q: string) =>
    cached('pokemon:' + q, () => request<PokemonDetail>('/pokemon/' + qs({ q }))),
  gameInfo: (q: string, game: string) =>
    request<GameInfo>('/game-info/' + qs({ q, game })),
  move: (q: string) => cached('move:' + q, () => request<MoveDetail>('/move/' + qs({ q }))),
  ability: (q: string) => cached('ability:' + q, () => request<AbilityDetail>('/ability/' + qs({ q }))),
  nature: (q: string) => cached('nature:' + q, () => request<NatureDetail>('/nature/' + qs({ q }))),
  item: (q: string) => cached('item:' + q, () => request<ItemDetail>('/item/' + qs({ q }))),
  sprite: (q: string) => cached('sprite:' + q, () => request<SpriteDetail>('/sprite/' + qs({ q }))),
  compare: (mode: string, a: string, b: string) =>
    request<CompareResult>('/compare/' + qs({ mode, a, b })),
  // `game` (a version-group key) gives the move's stats as they were there
  moveMeta: (names: string[], game = '', typesOnly = false) =>
    request<{ moves: Record<string, MoveMeta> }>(
      '/move-meta/' +
        qs({ names: names.join(','), game, types_only: typesOnly ? '1' : '' }),
    ),
  formMoves: (q: string) =>
    request<{ moves: string[][] }>('/form-moves/' + qs({ q })),

  // Favourites
  favourites: () => request<Favourite[]>('/favourites/'),
  addFavourite: (f: { kind: string; id: string; name: string; sprite?: string }) =>
    request<Favourite>('/favourites/', { method: 'POST', body: f }),
  deleteFavourite: (id: number) =>
    request<{ ok: boolean }>('/favourites/' + id + '/', { method: 'DELETE' }),

  // Teams (the Pokémon Team Builder)
  teams: () => request<Team[]>('/teams/'),
  team: (id: number) => request<Team>('/teams/' + id + '/'),
  createTeam: (t: { name: string; members: TeamMember[]; game?: string }) =>
    request<Team>('/teams/', { method: 'POST', body: t }),
  updateTeam: (id: number, t: { name: string; members: TeamMember[]; game?: string }) =>
    request<Team>('/teams/' + id + '/', { method: 'PUT', body: t }),
  deleteTeam: (id: number) =>
    request<{ ok: boolean }>('/teams/' + id + '/', { method: 'DELETE' }),
  // Live coverage: a pure computation, open to anyone (no login needed).
  teamCoverage: (members: (TeamMember | string | null)[]) =>
    request<TeamCoverage>('/team-coverage/', { method: 'POST', body: { members } }),
  // Share a team: freeze a copy and get back a short code. `community` posts
  // it to the Community Teams tab; `game` records the team's game;
  // `community_code` names an existing post to UPDATE in place (post-once);
  // `autoupdate` restricts that update to the community-post flow (a plain
  // "copy a link" must not touch an existing post).
  shareTeam: (teamId: number, opts?: { game?: string; community?: boolean; community_code?: string; autoupdate?: boolean }) =>
    request<SharedTeam>('/teams/share/', {
      method: 'POST',
      body: {
        team_id: teamId,
        ...(opts?.game ? { game: opts.game } : {}),
        ...(opts?.community ? { community: true } : {}),
        ...(opts?.community_code ? { community_code: opts.community_code } : {}),
        ...(opts?.autoupdate ? { autoupdate: true } : {}),
      },
    }),
  // Share the in-progress team straight from the builder (no save needed).
  shareTeamFromBuilder: (t: { name: string; members: TeamMember[]; game?: string; community?: boolean; community_code?: string; autoupdate?: boolean }) =>
    request<SharedTeam>('/teams/share/', {
      method: 'POST',
      body: {
        name: t.name,
        members: t.members,
        ...(t.game ? { game: t.game } : {}),
        ...(t.community ? { community: true } : {}),
        ...(t.community_code ? { community_code: t.community_code } : {}),
        ...(t.autoupdate ? { autoupdate: true } : {}),
      },
    }),
  // The Community Teams tab: community-shared teams with their ratings.
  communityTeams: (params?: { q?: string; game?: string; gimmick?: string; sort?: string }) =>
    request<CommunityTeam[]>('/community-teams/' + qs({
      q: params?.q || '',
      game: params?.game || '',
      gimmick: params?.gimmick || '',
      sort: params?.sort || '',
    })),
  // View a shared team by code. AllowAny: the link is enough.
  sharedTeam: (code: string) =>
    request<SharedTeamView>('/team/share/' + code + '/'),
  // Rate a shared team 1–5 stars (one rating per user; re-rating
  // overwrites). Requires an account.
  rateSharedTeam: (code: string, stars: number) =>
    request<{ ok: boolean; rating: number | null; rating_count: number; my_rating: number }>(
      '/team/share/' + code + '/rate/',
      { method: 'POST', body: { stars } },
    ),
};

// ---- data shapes (match the backend's JSON) ----

export interface PokemonEntry {
  id: string;
  name: string;
  sprite: string;
  sprite_alt?: string;
  sprite_3d?: boolean;
  sprite_sm?: string;
  sprite_sm_alt?: string;
  // The species this form belongs to ("rayquaza-mega" -> "rayquaza").
  species?: string;
  // The main-series games this Pokémon / form is in (for the game filter).
  games?: string[];
}

export interface Form {
  name: string;
  label: string;
  display_name?: string;
  // The held item that produces this form (a Mega Stone, Primal / Origin
  // orb, an Arceus plate, a fusion Key Item). null/absent for the base form.
  form_item?: string | null;
  current?: boolean;
  icon?: string;
  icon_alt?: string;
  sprite?: string;
  shiny_sprite?: string;
  female_sprite?: string;
  shiny_female_sprite?: string;
  sprites_by_gen?: Record<string, string>;
  shiny_sprites_by_gen?: Record<string, string>;
  female_sprites_by_gen?: Record<string, string>;
  shiny_female_sprites_by_gen?: Record<string, string>;
  types?: string[];
  stats?: Stat[];
  abilities?: Ability[];
  games?: [string, string][];
  evolution_tree?: EvolutionTree;
}

export interface Stat {
  name: string;
  label: string;
  value: number;
}

export interface Ability {
  name: string;
  is_hidden?: boolean;
  effect?: string;
  // True when this row is the form's Tera ability (Ogerpon's Embody Aspect),
  // shown with a "Tera" tag beside the name.
  tera?: boolean;
}

export interface PokemonDetail {
  q?: string;
  not_found?: boolean;
  pokemon?: {
    id: string;
    name: string;
    display_name?: string;
    species: string;
    dex_number?: number;
    // Chance of female in eighths (-1 genderless, 0 male-only, 8 female-only).
    gender_rate?: number;
    sprite: string;
    shiny_sprite?: string;
    female_sprite?: string;
    shiny_female_sprite?: string;
    sprites_by_gen?: Record<string, string>;
    shiny_sprites_by_gen?: Record<string, string>;
    female_sprites_by_gen?: Record<string, string>;
    shiny_female_sprites_by_gen?: Record<string, string>;
    types: string[];
    types_history?: { gen: number; types: string[] }[];
    stats: Stat[];
    stats_history?: { gen: number; stats: Stat[] }[];
    stat_total?: number;
    abilities: Ability[];
    abilities_history?: { gen: number; abilities: Ability[] }[];
    forms?: Form[];
    games: [string, string][];
    moves: { name: string; version_group: string; level?: number; method?: string; level_label: string }[];
    evolution_tree?: EvolutionTree;
    // The Pokémon's evolution line as a flat list of steps (one per edge),
    // for the "does not evolve" check on the detail page.
    evolution?: { src: string; dst: string }[];
    evolution_family?: EvolutionTree;
    // True when evolution_tree is a pure form-change tree (no evolution line),
    // so the Details tab titles that section "Forms" instead of "Evolution".
    form_tree?: boolean;
    // Forms that need a held item ({name, item}) and the form that needs
    // none; present on every form's page, a Mega's included.
    item_forms?: { name: string; item: string }[];
    base_form?: string | null;
    species_facts?: [string, string][];
    dex_by_game?: Record<string, string>;
    base_exp?: number;
    ev_yield?: string;
    height?: string;
    weight?: string;
    // set by the compare endpoint (with_default_game): the game the card
    // opens on, and whether its abilities section starts hidden
    default_game?: string;
    start_no_abilities?: boolean;
  };
  version_groups?: [string, string][];
  type_chart?: Record<string, Record<string, number>>;
}

export interface GameInfo {
  q?: string;
  not_found?: boolean;
  info?: {
    game: string;
    label: string;
    generation: number;
    name: string;
    species: string;
    not_yet?: boolean;
    evolves_from?: string;
    evolution?: {
      root: string;
      edges: {
        src: string;
        dst: string;
        src_slug: string;
        dst_slug: string;
        method: string;
        available: boolean;
        current: boolean;
        special: boolean;
      }[];
      special_edges: {
        src: string;
        dst: string;
        src_slug: string;
        dst_slug: string;
        method: string;
        available: boolean;
        current: boolean;
        special: boolean;
      }[];
    };
    // The natures that let this form happen (Toxtricity: the natures that keep
    // Attack >= Sp. Atk evolve into Amped, the rest into Low Key). Empty when
    // the form has no such requirement — the section is then not shown.
    evolution_natures?: string[];
    encounters?: {
      rows: {
        location: string;
        method: string;
        levels: string;
        chance: number;
        versions: string;
      }[];
      more: number;
      notes: { region: string; text: string; version: string }[];
      supported: boolean;
      from_notes: boolean;
    };
    types?: string[];
    abilities?: { name: string; hidden: boolean }[];
    no_abilities?: boolean;
    dex?: { name: string; number: number }[];
    entries?: { version: string; text: string }[];
    facts?: [string, string][];
    breeding?: [string, string][];
    no_breeding?: boolean;
  };
}

export interface MoveDetail {
  q?: string;
  not_found?: boolean;
  move?: {
    id: number;
    name: string;
    type?: string;
    power?: number | null;
    accuracy?: number | null;
    pp?: number | null;
    priority?: number;
    damage_class?: string;
    effect?: string;
    games?: {
      key: string;
      label: string;
      effect?: string;
      type?: string;
      power?: number | null;
      accuracy?: number | null;
      pp?: number | null;
      tm?: string;
      tm_cost?: string | null;
      tm_where?: string;
      tm_price?: string;
      tm_sell?: string;
    }[];
    tm_table?: { game: string; tm: string; price: string; cost?: number }[];
    learned_by?: {
      id: number;
      name: string;
      sprite: string;
      sprite_alt?: string;
      type1?: string;
      type2?: string;
      dex: number;
    }[];
  };
}

export interface AbilityDetail {
  q?: string;
  not_found?: boolean;
  ability?: {
    id: number;
    name: string;
    effect?: string;
    generation?: number;
    games?: { key: string; label: string; effect?: string }[];
    pokemon?: { id: number; name: string; hidden?: boolean; sprite: string; games?: string[] }[];
    pokemon_count?: number;
  };
}

export interface NatureDetail {
  q?: string;
  not_found?: boolean;
  nature?: {
    name: string;
    label: string;
    boost: string | null;
    decrease: string | null;
    description: string;
  };
  // The mint that gives this nature, and where each game hands mints out.
  mint?: { item: string; name: string; sprite: string; neutral: boolean };
  mint_games?: { key: string; label: string; where: string }[];
}

export interface ItemDetail {
  q?: string;
  not_found?: boolean;
  not_battle?: boolean;
  item?: {
    id: number;
    name: string;
    english_name?: string;
    category?: string;
    tags?: { key: string; label: string }[];
    cost?: number | null;
    fling_power?: number | null;
    sprite?: string;
    hq_sprite?: string;
    effect?: string;
    attributes?: string[];
    battle?: boolean;
    games?: {
      key: string;
      label: string;
      text?: string;
      effect?: string;
      sprites?: string[];
      cost?: string;
      sell?: string;
      bp?: string;
      vp?: string;
    }[];
    where?: Record<string, { cost?: string; sell?: string; bp?: string; vp?: string; finite: string[]; repeatable: string[] }>;
    where_loaded?: boolean;
    target_info?: {
      kind: string;
      title: string;
      mons: {
        id: number;
        name: string;
        label?: string;
        sprite: string;
        type1?: string;
        type2?: string;
        games?: string[];
      }[];
    };
    z_moves?: {
      from: string;
      pokemon: string;
      moves: { name: string; label: string }[];
    };
  };
}

export interface SpriteDetail {
  q?: string;
  not_found?: boolean;
  pokemon_name?: string;
  pokemon_id?: string;
  sprites?: { game: string; url: string; shiny?: string }[];
  forms?: {
    name: string;
    label: string;
    current?: boolean;
    sprites: { game: string; url: string; shiny?: string }[];
  }[];
}

export interface CompareResult {
  mode: string;
  a: string;
  b: string;
  same?: boolean;
  not_found?: boolean;
  missing?: string[];
  pa?: PokemonDetail['pokemon'];
  pb?: PokemonDetail['pokemon'];
  ma?: MoveDetail['move'];
  mb?: MoveDetail['move'];
  abil_a?: AbilityDetail['ability'];
  abil_b?: AbilityDetail['ability'];
  item_a?: ItemDetail['item'];
  item_b?: ItemDetail['item'];
  version_groups?: [string, string][];
  type_chart?: Record<string, Record<string, number>>;
}

export interface Favourite {
  id: number;
  kind: string;
  item_id: string;
  name: string;
  sprite?: string;
  created: string;
}

// ---- Teams (the Pokémon Team Builder) ----

// One slot of a team. `name` is the PokeAPI slug of the Pokémon ("" = empty
// slot); `sprite` is a display URL the front end fills in from its own
// Pokémon list. The builder can also set up to four moves, an item, the
// ability (with `hidden` marking the hidden one), a shiny toggle, a level,
// and per-stat IV / EV values (six numbers, Showdown stat order:
// HP, Atk, Def, SpA, SpD, Spe) — all of it rides in the team's JSON column.
export interface TeamMember {
  name: string;
  // Optional nickname, shown instead of the species name in the team slot.
  nickname?: string;
  sprite?: string;
  // Shiny 3D HOME render, shown in a slot when the member's shiny toggle is on.
  sprite_shiny?: string;
  moves?: string[];
  item?: string;
  ability?: string;
  hidden?: boolean;
  shiny?: boolean;
  level?: number;
  ivs?: number[];
  evs?: number[];
  // Nature slug ("" / undefined = neutral). Affects the displayed stat total.
  nature?: string;
  // Gender ("male" / "female"). Defaults to the species' more-likely sex; the
  // editor's gender button toggles it (disabled for a single-gender species).
  gender?: string;
  // Tera type slug ("" / undefined = none). Only offered in Scarlet / Violet,
  // Anything goes and All games.
  tera_type?: string;
}

export interface Team {
  id: number;
  name: string;
  members: TeamMember[];
  game?: string;
  created: string;
  updated: string;
}

export interface CoverageEntry {
  type: string;
  best: number;
  label: 'immune' | 'resistant' | 'weak';
}

// /api/team-coverage/: the team's best multiplier per attacking type (worst
// first), each member's types (for a badge per slot), and a full 18-type
// chart (for the grid the Pokemon page uses).
export interface TeamCoverage {
  coverage: CoverageEntry[];
  types: Record<string, string[]>;
  chart?: Record<string, Record<string, number>>;
  // Per-slot grids {type: [multiplier per slot, null for an empty slot]}:
  // damage each member takes from a type / deals into a type.
  taken?: Record<string, (number | null)[]>;
  dealt?: Record<string, (number | null)[]>;
}

interface SharedTeam {
  code: string;
  name: string;
  members: TeamMember[];
  game?: string;
  community?: boolean;
  owner_name: string;
  created: string;
}

// /api/team/share/<code>/: the shared copy plus its live coverage and each
// member's types (for the slot badges), and its 1–5 star ratings (the
// average, the count, and the caller's own star — null for a logged-out
// viewer).
export interface SharedTeamView extends SharedTeam {
  coverage: CoverageEntry[];
  taken?: Record<string, (number | null)[]>;
  dealt?: Record<string, (number | null)[]>;
  types: Record<string, string[]>;
  rating?: number | null;
  rating_count?: number;
  my_rating?: number | null;
}

// One card on the Community Teams tab: a community-shared team plus its
// live types (for the slot badges), its 1–5 star rating (average, count, and
// the caller's own), and the battle gimmicks on the team (for the filter).
export interface CommunityTeam extends SharedTeam {
  types: Record<string, string[]>;
  rating?: number | null;
  rating_count?: number;
  my_rating?: number | null;
  gimmicks?: string[];
  owner_avatar?: string;
  owner_joined?: string | null;
}

export interface FilterEntry {
  t?: string | string[];
  c?: string;
  g?: number;
  x?: string;
  f?: string;
  u?: string[];
  mc?: string;
  ic?: string;
  it?: string[];
  gm?: string[];
  k?: string;
  sides?: FilterEntry[];
  [key: string]: unknown;
}

export type { MoveMeta } from '../lib/shared';
