// The filter-bar data model (ported from the original site's filters.js).
// The React FilterBar component drives the UI; these functions decide which
// of the search results a set of chosen filters keeps.

import type { FilterEntry } from '../api/client';
export type { FilterEntry } from '../api/client';
import { GAME_OPTIONS, ANYTHING_GOES } from './games';

const TYPES = ['normal', 'fire', 'water', 'electric', 'grass', 'ice',
  'fighting', 'poison', 'ground', 'flying', 'psychic', 'bug', 'rock',
  'ghost', 'dragon', 'dark', 'steel', 'fairy', 'stellar'];
const REGIONS = ['Kanto', 'Johto', 'Hoenn', 'Sinnoh', 'Unova', 'Kalos',
  'Alola', 'Galar', 'Paldea'];
// The five non-HP stats a nature can raise / lower (display order).
const NATURE_STATS = ['Attack', 'Defense', 'Sp. Atk', 'Sp. Def', 'Speed'];

export function cap(s: string | null | undefined): string {
  s = String(s || '').replace(/-/g, ' ');
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function genLabel(n: number): string {
  return 'Gen ' + n + (REGIONS[n - 1] ? ' (' + REGIONS[n - 1] + ')' : '');
}

function has(arr: unknown, v: string): boolean {
  return !!arr && (arr as string[]).indexOf(v) !== -1;
}

function distinct(data: Record<string, FilterEntry>, pick: (e: FilterEntry) => unknown[]): string[] {
  const seen: Record<string, boolean> = {};
  for (const k of Object.keys(data)) {
    for (const v of pick(data[k]) || []) {
      if (v != null && v !== '') seen[String(v)] = true;
    }
  }
  return Object.keys(seen);
}

function asArr(v: string | string[] | undefined): string[] {
  if (Array.isArray(v)) return v;
  if (v) return [v];
  return [];
}

function ordered(values: string[], order: string[]): string[] {
  const known = order.filter((v) => values.indexOf(v) !== -1);
  const rest = values.filter((v) => order.indexOf(v) === -1).sort();
  return known.concat(rest);
}

function gens(data: Record<string, FilterEntry>): number[] {
  return distinct(data, (e) => [e.g])
    .map(Number)
    .sort((a, b) => a - b);
}

export interface Field {
  id: string;
  label: string;
  multi?: boolean;
  max?: number;
  top?: boolean;
  // A single toggle button (on/off) instead of a dropdown — e.g. the
  // natures "Neutral" filter. When off the field is not active.
  button?: boolean;
  options: (d: Record<string, FilterEntry>) => [string, string][];
  test: (e: FilterEntry, v: string) => boolean;
}

function typeField(label: string, pick: (e: FilterEntry) => string[], multi: boolean): Field {
  return {
    id: 'type',
    label,
    multi,
    max: 2,
    options: (d) =>
      ordered(distinct(d, pick), TYPES).map((t) => [t, cap(t)]),
    test: (e, v) => has(pick(e), v),
  };
}

const genField: Field = {
  id: 'gen',
  label: 'Generation',
  options: (d) => gens(d).map((n) => [String(n), genLabel(n)]),
  test: (e, v) => String(e.g) === v,
};

const genderField: Field = {
  id: 'gender',
  label: 'Gender',
  options: (data) => {
    const names: Record<string, string> = {
      both: 'Male or female', female: 'Female only',
      male: 'Male only', none: 'Genderless',
    };
    const found = distinct(data, (e) => [e.x]);
    return ['both', 'female', 'male', 'none']
      .filter((k) => found.indexOf(k) !== -1)
      .map((k) => [k, names[k]] as [string, string]);
  },
  test: (e, v) => e.x === v,
};

const formField: Field = {
  id: 'form',
  label: 'Form',
  options: (data) => {
    const names: Record<string, string> = {
      base: 'Base form', mega: 'Mega', gmax: 'Gigantamax',
      tera: 'Terastal', regional: 'Regional', gender: 'Gender',
      other: 'Other forms',
    };
    const found = distinct(data, (e) => [e.f]);
    return ['base', 'mega', 'gmax', 'tera', 'regional', 'gender', 'other']
      .filter((k) => found.indexOf(k) !== -1)
      .map((k) => [k, names[k]] as [string, string]);
  },
  test: (e, v) => e.f === v,
};

// Item categories left out of the Category filter (add a slug to hide more).
const HIDDEN_ITEM_CATEGORIES = ['picnic'];

const FIELDS: Record<string, Field[]> = {
  pokemon: [
    typeField('Type', (e) => asArr(e.t), true),
    genField,
    genderField,
    formField,
  ],
  move: [
    typeField('Type', (e) => asArr(e.t), false),
    {
      id: 'category',
      label: 'Category',
      options: (d) =>
        ordered(distinct(d, (e) => [e.c]), ['physical', 'special', 'status'])
          .map((c) => [c, cap(c)]),
      test: (e, v) => e.c === v,
    },
    genField,
  ],
  ability: [
    genField,
    {
      id: 'effect',
      label: 'Effect',
      options: (d) => {
        const names: Record<string, string> = {
          form: 'Changes form',
          'stat-up': 'Boosts stats',
          'stat-down': 'Lowers stats',
          'move-type': 'Changes move type',
          weather: 'Sets weather',
          'damage-up': 'Increases damage dealt',
          'damage-down': 'Reduces damage taken',
        };
        const found = distinct(d, (e) => asArr(e.ef as string[] | undefined));
        return Object.keys(names)
          .filter((k) => found.indexOf(k) !== -1)
          .map((k) => [k, names[k]] as [string, string]);
      },
      test: (e, v) => has(e.ef, v),
    },
  ],
  // A nature boosts one non-HP stat and lowers another (the neutral natures
  // affect nothing). Three independent controls: a "Stat increase" dropdown
  // (which stat it raises), a "Stat decrease" dropdown (which it lowers), and
  // a "Neutral" toggle button (natures that affect nothing). Pick any
  // combination — a nature must satisfy every active one.
  nature: [
    {
      id: 'increase',
      label: 'Stat increase',
      options: () => NATURE_STATS.map((s) => [s, s] as [string, string]),
      test: (e, v) => (e.boost as string | null | undefined) === v,
    },
    {
      id: 'decrease',
      label: 'Stat decrease',
      options: () => NATURE_STATS.map((s) => [s, s] as [string, string]),
      test: (e, v) => (e.decrease as string | null | undefined) === v,
    },
    {
      id: 'neutral',
      label: 'Neutral',
      button: true,
      options: () => [['on', 'Neutral']] as [string, string][],
      test: (e) =>
        !(e.boost as string | null | undefined) &&
        !(e.decrease as string | null | undefined),
    },
  ],
  item: [
    {
      id: 'category',
      label: 'Category',
      options: (d) =>
        distinct(d, (e) => [e.c])
          .filter((c) => !HIDDEN_ITEM_CATEGORIES.includes(c))
          .sort()
          .map((c) => [c, cap(c)]),
      test: (e, v) => e.c === v,
    },
    {
      id: 'use',
      label: 'Used',
      options: () => [['held', 'Held by a Pokémon'], ['battle', 'From the bag']],
      test: (e, v) => has(e.u, v),
    },
    {
      id: 'tag',
      label: 'Tag',
      options: (d) => {
        const names: Record<string, string> = { evolution: 'Evolution', form: 'Form changing', key: 'Key item' };
        const found = distinct(d, (e) => asArr(e.it));
        return ['evolution', 'form', 'key']
          .filter((k) => found.indexOf(k) !== -1)
          .map((k) => [k, names[k]]);
      },
      test: (e, v) => has(e.it, v),
    },
    {
      id: 'game',
      label: 'Game',
      options: (d) => {
        const found = distinct(d, (e) => asArr(e.gm));
        return GAME_OPTIONS
          .filter((o) => o.key !== ANYTHING_GOES && found.indexOf(o.key) !== -1)
          .map((o) => [o.key, o.label] as [string, string]);
      },
      test: (e, v) => has(e.gm, v),
    },
  ],
  // The Favourites page mixes every kind of search in one list.
  favourites: [
    {
      id: 'kind',
      label: 'Kind',
      top: true,
      options: (d) => {
        const names: Record<string, string> = {
          pokemon: 'Pokémon', move: 'Moves', ability: 'Abilities',
          item: 'Items', sprite: 'Sprites', compare: 'Comparisons',
        };
        const found = distinct(d, (e) => [e.k]);
        return Object.keys(names)
          .filter((k) => found.indexOf(k) !== -1)
          .map((k) => [k, names[k]]);
      },
      test: (e, v) => e.k === v,
    },
    typeField('Type', (e) => asArr(e.t), true),
    genField,
    genderField,
    formField,
    {
      id: 'mcat',
      label: 'Move category',
      options: (d) =>
        ordered(distinct(d, (e) => [e.mc]), ['physical', 'special', 'status'])
          .map((c) => [c, cap(c)]),
      test: (e, v) => e.mc === v,
    },
    {
      id: 'icat',
      label: 'Item category',
      options: (d) => distinct(d, (e) => [e.ic]).sort().map((c) => [c, cap(c)]),
      test: (e, v) => e.ic === v,
    },
    {
      id: 'use',
      label: 'Item used',
      options: (d) => {
        const found = distinct(d, (e) => asArr(e.u));
        return (
          [['held', 'Held by a Pokémon'], ['battle', 'From the bag']] as [string, string][]
        ).filter((o) => found.indexOf(o[0]) !== -1);
      },
      test: (e, v) => has(e.u, v),
    },
    {
      id: 'tag',
      label: 'Item tag',
      options: (d) => {
        const names: Record<string, string> = { evolution: 'Evolution', form: 'Form changing', key: 'Key item' };
        const found = distinct(d, (e) => asArr(e.it));
        return ['evolution', 'form', 'key']
          .filter((k) => found.indexOf(k) !== -1)
          .map((k) => [k, names[k]]);
      },
      test: (e, v) => has(e.it, v),
    },
  ],
};

export function fieldsFor(kind: string): Field[] {
  return FIELDS[kind] || [];
}

export type Chosen = Record<string, string | string[]>;

export function fieldCount(chosen: Chosen): number {
  return Object.keys(chosen).length;
}

function passes(entry: FilterEntry, f: Field, chosen: Chosen): boolean {
  const v = chosen[f.id];
  if (!v) return true;
  if (f.multi) {
    return (v as string[]).every((x) => f.test(entry, x));
  }
  return f.test(entry, v as string);
}

// Does one entry (or one side of a comparison) pass every non-`top` filter?
function entryMatches(
  entry: FilterEntry,
  fields: Field[],
  chosen: Chosen,
): boolean {
  if (fieldCount(chosen) === 0) return true;
  if (entry.sides) {
    return fields.every((f) => !f.top || passes(entry, f, chosen))
      && entry.sides.some((side) =>
        fields.every((f) => f.top || passes(side, f, chosen)));
  }
  return fields.every((f) => passes(entry, f, chosen));
}

// A list of names (or {name} objects) filtered by the chosen filters.
export function applyFilters<T extends { name: string } | string>(
  list: T[],
  data: Record<string, FilterEntry>,
  fields: Field[],
  chosen: Chosen,
): T[] {
  if (fieldCount(chosen) === 0 || !Object.keys(data).length) return list;
  return list.filter((item) => {
    const name = typeof item === 'string' ? item : item.name;
    const entry = data[name];
    if (!entry) return false;
    return entryMatches(entry, fields, chosen);
  });
}
