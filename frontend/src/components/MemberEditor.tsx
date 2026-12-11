import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router';
import { api, type MoveMeta, type PokemonDetail, type TeamMember } from '../api/client';
import { NumberInput } from './NumberInput';
import { pokemonDisplayName } from '../lib/slugLabel';
import { cap, fmtPriority, finalStat, genderForm, gameHasShiny } from '../lib/shared';
import { useAuth } from '../context/AuthContext';
import { TypeBadge, TypeBadges } from './TypeBadge';
import { NameSearchBox } from './NameSearchBox';
import { FilterBar } from './FilterBar';
import { fieldsFor } from '../lib/filters';
import { GAME_GEN } from '../lib/games';
import { ConfirmDialog } from './ConfirmDialog';
import { RowSpacer, useVirtualRows } from '../lib/useVirtualRows';
import { NATURES, natureDesc, natureMod as natureModFor } from '../lib/natures';
import { gimmickBlocks, type ItemKind } from '../lib/gimmicks';

// Showdown stat order, used for the six stats.
const STAT_LABELS = ['HP', 'Atk', 'Def', 'SpA', 'SpD', 'Spe'];
// The same six, as PokeAPI's canonical stat `name` (the order base stats are
// looked up in — the API's short labels don't match STAT_LABELS).
const STAT_KEYS = ['hp', 'attack', 'defense', 'special-attack', 'special-defense', 'speed'];
const IV_MAX = 31;
// 252 EVs = 63 stat points, the practical per-stat cap (255 gives the same
// 63, so 252 is the clean number players use, e.g. 252 / 252 / 6 = 510).
const EV_MAX = 252;
const CHUNK = 40;
// Every move in the game data, loaded once for "Anything goes" mode.
let allMovesCache: string[] | null = null;
// Every ability, loaded once for "Anything goes" mode.
let allAbilitiesCache: string[] | null = null;
let itemEffectsCache: Record<string, string> | null = null;

const TERA_TYPES = [
  'normal', 'fire', 'water', 'electric', 'grass', 'ice', 'fighting', 'poison',
  'ground', 'flying', 'psychic', 'bug', 'rock', 'ghost', 'dragon', 'dark',
  'steel', 'fairy', 'stellar',
];

interface Props {
  member: TeamMember;
  items: string[];                 // the global item list (for the item picker)
  onChange: (member: TeamMember) => void;
  onChangePokemon: () => void;     // reopen the Pokémon picker
  onClear: () => void;
  // Logged-out users get the page-level save prompt instead of being sent
  // to the login page mid-edit.
  onPromptSave: () => void;
  // The selected game ("" = None). Restricts the moves to those learnable in
  // that game, the abilities to the ones it had by then, and the sprite to
  // that game's render.
  game?: string;
  // "Anything goes" mode: the move list is every move, not just the learnset.
  anythingGoes?: boolean;
  // Mega Stones / Z-Crystals by slug: with them a Pokémon gets one gimmick
  // (every rule set but Anything goes).
  itemKinds?: Record<string, ItemKind>;
}

// The per-Pokémon editor. Top to bottom: an action line (level, shiny,
// change Pokémon, save, remove), the main row (sprite | the four selected
// moves | IV/EV sliders), then ability + item, then the searchable moves
// list. Moves and abilities come from the Pokémon's own record (fetched once
// per Pokémon); the item comes from the site's item list.
// PokeAPI's animated Gen 5 sprite for a form, derived from its HOME render URL
// (.../other/home/493-fairy.png -> .../black-white/animated/493-fairy.gif;
// the shiny render maps to the animated/shiny folder). "" when the URL is
// not a HOME render.
const ANIMATED_BASE =
  'https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/versions/generation-v/black-white/animated/';
function animatedFromHome(url: string): string {
  const m = /\/other\/home\/(shiny\/)?([\w-]+)\.png$/.exec(url);
  return m ? ANIMATED_BASE + (m[1] || '') + m[2] + '.gif' : '';
}

export function MemberEditor({
  member,
  items,
  onChange,
  onChangePokemon,
  onClear,
  onPromptSave,
  game,
  anythingGoes = false,
  itemKinds = {},
}: Props) {
  const { user, isFav, toggleFavourite } = useAuth();
  const [detail, setDetail] = useState<PokemonDetail | null>(null);
  const [moveQuery, setMoveQuery] = useState('');
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [loading, setLoading] = useState(false);
  // The move pool after the Type / Category filters are applied (the
  // FilterBar drives this; the text query then filters within it).
  const [keepSlugs, setKeepSlugs] = useState<Set<string> | null>(null);

  const name = member.name;

  // Anything goes: the picker offers every move, whether or not this Pokémon
  // learns it.
  const [allMoves, setAllMoves] = useState<string[]>(allMovesCache || []);
  useEffect(() => {
    if (!anythingGoes || allMovesCache) return;
    let cancelled = false;
    api.moveList()
      .then((l) => {
        allMovesCache = Array.isArray(l) ? l : [];
        if (!cancelled) setAllMoves(allMovesCache);
      })
      .catch(() => { /* the picker just falls back to the learnset */ });
    return () => { cancelled = true; };
  }, [anythingGoes]);

  // One-line item effects, shown under each name in the item suggestions.
  const [itemEffects, setItemEffects] = useState<Record<string, string>>(
    itemEffectsCache || {},
  );
  useEffect(() => {
    if (itemEffectsCache) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // The server builds the list in the background on first use, so an empty
    // or partial answer is retried a few times.
    const load = (tries: number) => {
      api.itemEffects()
        .then((m) => {
          const got = m && typeof m === 'object' ? m : {};
          if (cancelled) return;
          setItemEffects(got);
          if (Object.keys(got).length > 150 || tries >= 6) {
            itemEffectsCache = got;
          } else {
            timer = setTimeout(() => load(tries + 1), 5000);
          }
        })
        .catch(() => {
          if (!cancelled && tries < 6) timer = setTimeout(() => load(tries + 1), 5000);
        });
    };
    load(0);
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, []);

  // Anything goes: the ability field becomes a search over every ability.
  const [allAbilities, setAllAbilities] = useState<string[]>(allAbilitiesCache || []);
  useEffect(() => {
    if (!anythingGoes || allAbilitiesCache) return;
    let cancelled = false;
    api.abilityList()
      .then((l) => {
        allAbilitiesCache = Array.isArray(l) ? l : [];
        if (!cancelled) setAllAbilities(allAbilitiesCache);
      })
      .catch(() => { /* the field falls back to the Pokémon's own abilities */ });
    return () => { cancelled = true; };
  }, [anythingGoes]);

  // Fetch this Pokémon's move list and abilities once per Pokémon.
  useEffect(() => {
    if (!name) return;
    let cancelled = false;
    setLoading(true);
    setDetail(null);
    api.pokemon(name)
      .then((d) => { if (!cancelled) setDetail(d); })
      .catch(() => { if (!cancelled) setDetail(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [name]);

  const p = detail?.pokemon;
  // The generation the selected game belongs to ("None" -> no limit).
  const gameGen = game ? GAME_GEN[game] : undefined;

  const moves = useMemo(() => {
    if (anythingGoes && allMoves.length) {
      return allMoves.map((raw) => {
        const slug = String(raw).toLowerCase().replace(/\s+/g, '-');
        return { name: slug.replace(/-/g, ' '), slug, vg: '', level: '' };
      });
    }
    const seen: Record<string, boolean> = {};
    const out: { name: string; slug: string; vg: string; level: string }[] = [];
    for (const m of p?.moves || []) {
      if (game && m.version_group !== game) continue;
      const slug = (m.name || '').toLowerCase();
      const n = (m.name || '').replace(/-/g, ' ');
      if (n && !seen[n]) {
        seen[n] = true;
        out.push({
          name: n,
          slug,
          vg: m.version_group,
          level: m.level_label || '',
        });
      }
    }
    return out;
  }, [p, game, anythingGoes, allMoves]);

  // The abilities this Pokémon had by the selected game's generation: its
  // current list, walked back through the per-generation history.
  const abilities = useMemo(() => {
    const base = (p?.abilities || []).map(
      (a) => ({
        name: (a.name || '').replace(/-/g, ' '),
        hidden: !!a.is_hidden,
        effect: a.effect || '',
      }),
    );
    if (!gameGen) return base.filter((a) => a.name);
    const hist = p?.abilities_history || [];
    const idx = hist.findIndex((h) => h.gen >= gameGen);
    const list = idx === -1 ? base : (hist[idx].abilities || []).map(
      (a) => ({
        name: (a.name || '').replace(/-/g, ' '),
        hidden: !!a.is_hidden,
        effect: a.effect || '',
      }),
    );
    // Hidden abilities did not exist before generation 5.
    return list.filter((a) => a.name && (!a.hidden || gameGen >= 5));
  }, [p, gameGen]);

  // The ability defaults to the first one alphabetically (never "(default)").
  const defaultAbility = useMemo(() => {
    if (!abilities.length) return '';
    return [...abilities].sort((a, b) => a.name.localeCompare(b.name))[0].name;
  }, [abilities]);
  const ability = member.ability || defaultAbility;

  const selectedMoves = (member.moves || []).slice(0, 4);
  const ivs = (member.ivs || [0, 0, 0, 0, 0, 0]).slice(0, 6);
  const evs = (member.evs || [0, 0, 0, 0, 0, 0]).slice(0, 6);
  while (ivs.length < 6) ivs.push(0);
  while (evs.length < 6) evs.push(0);
  // Base stats in STAT_LABELS order (looked up by the canonical PokeAPI name,
  // since the API's short labels don't match those). Missing while the detail
  // is still loading.
  const baseStats = p?.stats
    ? STAT_KEYS.map((k) => p.stats!.find((s) => s.name === k)?.value ?? 0)
    : null;
  const level = Math.max(1, Math.min(100, member.level ?? 50));

  // If the member is holding the item that turns this Pokémon into a form
  // (a Mega Stone, Primal / Origin orb, an Arceus plate, a fusion Key Item),
  // that form becomes the "active" one: the name, the sprite, and the stats
  // all reflect it. The backend's per-form records carry each form's own
  // stats (and display name), so swapping the item re-renders the form.
  const activeForm = useMemo(() => {
    if (!member.item || !p?.forms) return undefined;
    return p.forms.find((f) => f.form_item === member.item);
  }, [member.item, p]);
  // One gimmick per Pokémon (every rule set but Anything goes): a Mega or
  // Gigantamax can't Tera or hold a Z-Crystal, a Tera / Z-Crystal Pokémon
  // can't hold a Mega Stone, ... The Tera field is greyed out and the other
  // gimmicks' items are left out of the item picker.
  const blocks = gimmickBlocks(member, itemKinds);
  const teraBlocked = !anythingGoes && blocks.tera;
  // The item picker's filters. The Game filter (sort by the items in a game)
  // is offered in Anything goes and All games; with one game picked every item
  // is already from that game, so it is left out.
  const specificGame = !anythingGoes && !!game;
  const itemFilterFields = useMemo(
    () => fieldsFor('item').filter((f) => !(specificGame && f.id === 'game')),
    [specificGame],
  );
  const pickerItems = useMemo(
    () =>
      anythingGoes
        ? items
        : items.filter((n) => {
            const k = itemKinds[n];
            return !((k === 'mega' && blocks.hideMega) ||
                     (k === 'z' && blocks.hideZ));
          }),
    [items, itemKinds, anythingGoes, blocks.hideMega, blocks.hideZ],
  );
  // The name shown for the member: the form's display name when a form item
  // is held, otherwise the base species name.
  const displayName = activeForm?.display_name
    ? activeForm.display_name
    : pokemonDisplayName(name);
  // The Pokémon's types for the badges under the sprite (the held-item form's
  // own types when a form is in effect).
  const mainTypes = activeForm?.types ?? p?.types ?? [];
  // The stats to use: the active form's own base stats when a form is in
  // effect, else the base record's stats.
  const formStats = activeForm?.stats
    ? STAT_KEYS.map((k) =>
        activeForm.stats!.find((s) => s.name === k)?.value ?? 0,
      )
    : baseStats;

  // The nature picker: an explicit "neutral" (no nature) plus the 25 natures.
  const nature = member.nature || '';
  const setNature = (n: string) => patch({ nature: n || undefined });

  // Gender. The species' gender rate (PokeAPI: chance of female in eighths —
  // -1 genderless, 0 male-only, 8 female-only, else 1-7) decides the default
  // (the more-likely sex) and whether the button is clickable at all. A
  // single-gender / genderless species is locked to its sex (or "—").
  const genderRate = p?.gender_rate;
  const gf = genderForm(member.name);
  const genderless = genderRate === -1;
  const genderLocked =
    genderless || genderRate === 0 || genderRate === 8;
  const effectiveGender: string | null =
    (gf ? (gf.female ? 'female' : 'male') : member.gender) ||
    (genderless
      ? null
      : genderRate === 8
        ? 'female'
        : genderRate === 0
          ? 'male'
          : 'male');
  const toggleGender = () => {
    if (genderLocked) return;
    if (gf) {
      // Male / Female are separate records: switch the slot to the other one
      // (the parent re-derives the slot's sprite from the new name).
      onChange({ ...member, name: gf.other, gender: gf.female ? 'male' : 'female' });
      return;
    }
    patch({
      gender: effectiveGender === 'female' ? 'male' : 'female',
    });
  };

  // The ability picker is a custom dropdown (not a native <select>): each
  // entry is the full width of the field, with the ability name in bold on
  // the first line and its effect wrapping on the line(s) below — a native
  // option can't be partially bolded or wrapped reliably. `abilityOpen`
  // toggles the list; a ref + document listener close it on outside clicks.
  const [abilityOpen, setAbilityOpen] = useState(false);
  const abilityRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!abilityOpen) return;
    const onDown = (e: MouseEvent) => {
      if (abilityRef.current && !abilityRef.current.contains(e.target as Node)) {
        setAbilityOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setAbilityOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [abilityOpen]);

  // The nature picker is the same kind of custom dropdown: nature name in
  // bold, what it does underneath.
  const [natureOpen, setNatureOpen] = useState(false);
  const natureRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!natureOpen) return;
    const onDown = (e: MouseEvent) => {
      if (natureRef.current && !natureRef.current.contains(e.target as Node)) {
        setNatureOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setNatureOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [natureOpen]);

  const patch = (p2: Partial<TeamMember>) => onChange({ ...member, ...p2 });

  // A game with no shinies (generation I): clear shiny when it is picked.
  useEffect(() => {
    if (member.shiny && !gameHasShiny(game)) patch({ shiny: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [game, member.shiny]);

  // Choosing an item that turns this Pokémon into another form (an Arceus
  // plate, a Silvally memory, ...) renames the member to that form, so the
  // slot's sprite / name / types follow it; an item that is not a form item
  // puts it back on its base form (the one that needs no item).
  const setItem = (n: string) => {
    // typed text can't bypass what the picker hides
    if (n && !pickerItems.includes(n)) return;
    // Every form of the species that needs an item. The record of a Mega /
    // Primal form has no Form buttons of its own, so this comes from the
    // species (item_forms), not from p.forms, and works from any form's page.
    const opts: { name: string; item: string }[] = p?.item_forms?.length
      ? p.item_forms
      : (p?.forms || [])
          .filter((f) => f.form_item)
          .map((f) => ({ name: f.name, item: f.form_item as string }));
    const baseName =
      p?.base_form || (p?.forms || []).find((f) => !f.form_item)?.name;
    // A new form has its own ability (Tough Claws, ...): drop the old
    // choice so the default for the new form applies. Moves are kept.
    const reform = (name: string): TeamMember => ({
      ...member, item: n, name, ability: undefined, hidden: false,
    });
    const target = n ? opts.find((o) => o.item === n) : undefined;
    if (target) {
      if (target.name !== member.name) {
        onChange(reform(target.name));
        return;
      }
    } else {
      // item removed / swapped for a non-form item: back to the base form
      const inFormNow = opts.some((o) => o.name === member.name);
      if (inFormNow && baseName && baseName !== member.name) {
        onChange(reform(baseName));
        return;
      }
    }
    patch({ item: n });
  };

  const toggleMove = (mv: string) => {
    const cur = member.moves || [];
    if (cur.includes(mv)) {
      patch({ moves: cur.filter((x) => x !== mv) });
    } else if (cur.length < 4) {
      patch({ moves: [...cur, mv] });
    }
  };

  const setIv = (i: number, v: number) => {
    const next = ivs.slice();
    next[i] = Math.max(0, Math.min(IV_MAX, v));
    patch({ ivs: next });
  };
  // A Pokémon can only have 508 EVs in total, so setting one stat caps the
  // value at whatever headroom the other stats leave.
  const EV_TOTAL_MAX = 508;
  const setEv = (i: number, v: number) => {
    const next = evs.slice();
    const others = next.reduce((sum, x, j) => (j === i ? sum : sum + x), 0);
    next[i] = Math.max(0, Math.min(EV_MAX, Math.min(v, EV_TOTAL_MAX - others)));
    patch({ evs: next });
  };

  // The pool after the Type / Category filters (movePool, driven by the
  // FilterBar) is narrowed further by the typed query.
  // Always built from the current learnable `moves`, so a stale filter result
  // can never show a move this Pokémon (in this game) can't learn.
  const filteredMoves = moves.filter(
    (m) =>
      (!keepSlugs || keepSlugs.has(m.slug)) &&
      m.name.toLowerCase().includes(moveQuery.trim().toLowerCase()),
  );

  // The moves filter shows only Type + Category (not the full moves set —
  // no Generation). The FilterBar narrows `moves` down to `movePool`; it
  // matches on each move's slug (the filter-data keys are slugs).
  const moveFields = useMemo(
    () =>
      fieldsFor('move').filter(
        (f) => f.id === 'type' || f.id === 'category',
      ),
    [],
  );
  const onMoveFilter = (filtered: { name: string }[]) => {
    // `filtered` carries the passing slugs; keep the matching moves.
    setKeepSlugs(new Set(filtered.map((f) => f.name)));
  };

  // Move metadata (type / category / power / acc / priority / pp) for the
  // four selected moves *and* the moves shown in the picker list, fetched in
  // chunks as they appear.
  const pickVr = useVirtualRows<HTMLTableSectionElement>({
    count: filteredMoves.length,
    estimate: 40,
  });
  const pickerSlugs = filteredMoves
    .slice(pickVr.first, pickVr.last)
    .map((m) => m.slug);
  const meMeta = useMoveMeta(
    Array.from(
      new Set([
        ...selectedMoves.map((m) => m.toLowerCase().replace(/\s+/g, '-')),
        ...pickerSlugs,
      ]),
    ),
    game || '',
  );

  // The per-Pokémon save toggle: saves this Pokémon to the account's Saved
  // list. A logged-out user gets the page's save prompt (their team draft is
  // kept) instead of a hard redirect mid-edit.
  const saved = isFav('pokemon', name);
  const toggleSaved = () => {
    if (!user) {
      onPromptSave();
      return;
    }
    toggleFavourite({
      kind: 'pokemon',
      id: name,
      name: pokemonDisplayName(name),
      sprite: member.sprite,
    });
  };

  return (
    <div className="member-editor">
      {/* Action line: the Pokémon's name, level, shiny, tera, save, change, remove.
          The name leads the line so it's clear which slot this is. */}
      <div className="me-action-row">
        <h3 className="me-title">
          <input
            type="text"
            className="me-nickname"
            value={member.nickname || ''}
            placeholder={displayName}
            maxLength={18}
            spellCheck={false}
            aria-label={'Nickname (' + displayName + ')'}
            title="Nickname — leave empty to use the Pokémon's name"
            onChange={(e) => patch({ nickname: e.target.value || undefined })}
          />
          {p && <span className="dex">#{p.dex_number ?? p.id}</span>}
        </h3>
        <label className="me-level">
          <span>Level</span>
          <NumberInput
            min={1}
            max={100}
            value={member.level ?? 50}
            onStep={(v) => patch({ level: v })}
            onChange={(e) => {
              const v = parseInt(e.target.value, 10);
              patch({ level: Number.isFinite(v) ? Math.max(1, Math.min(100, v)) : 50 });
            }}
          />
        </label>
        {gameHasShiny(game) && (
          <button
            type="button"
            className={'game-btn me-shiny-btn' + (member.shiny ? ' active' : '')}
            title={member.shiny ? 'Shiny on — click for normal' : 'Make shiny'}
            aria-label="Shiny"
            aria-pressed={!!member.shiny}
            onClick={() => patch({ shiny: !member.shiny })}
          >
            ✨
          </button>
        )}
        {(anythingGoes || !game || game === 'scarlet-violet') && (
          <label className={'me-tera' + (teraBlocked ? ' blocked' : '')}>
            <span>Tera</span>
            <select
              value={member.tera_type || ''}
              disabled={teraBlocked}
              title={teraBlocked
                ? 'A Mega, Gigantamax or Z-Crystal Pokémon cannot Terastallize'
                : ''}
              onChange={(e) => patch({ tera_type: e.target.value })}
            >
              <option value="">None</option>
              {TERA_TYPES.map((t) => (
                <option key={t} value={t}>{t.charAt(0).toUpperCase() + t.slice(1)}</option>
              ))}
            </select>
          </label>
        )}
        <div className="me-action-buttons">
          <label
            className={'fav-toggle me-save-toggle' + (saved ? ' me-save-on' : '')}
            title={saved ? 'Saved — click to remove from Saved' : 'Save this Pokémon'}
          >
            <input
              type="checkbox"
              checked={saved}
              onChange={toggleSaved}
            />
            <span className="toggle-text">{saved ? 'Saved' : 'Save'}</span>
            <span className="toggle-slider"></span>
          </label>
          <button
            type="button"
            className="member-editor-btn"
            onClick={onChangePokemon}
          >
            Change Pokémon
          </button>
          <button
            type="button"
            className="member-editor-btn member-editor-btn-danger"
            onClick={() => setConfirmRemove(true)}
          >
            Remove
          </button>
          <ConfirmDialog
            open={confirmRemove}
            title={'Remove ' + displayName + '?'}
            message="This removes the Pokémon and its moves, item and stats from this slot."
            confirmLabel="Remove"
            onConfirm={() => { setConfirmRemove(false); onClear(); }}
            onCancel={() => setConfirmRemove(false)}
          />
        </div>
      </div>

      {/* Main row: sprite | the four selected moves | IVs / EVs. */}
      <div className="me-main-row">
        <div className="me-sprite-col">
          {/* The big sprite is PokeAPI's own (animated) sprite — the same
              source the Pokémon page uses: the selected game's sprite when a
              game is set, the most recent one for "All games", and the shiny
              variant when the shiny toggle is on. (The team slots use the
              3D HOME stills instead; the editor uses the moving sprite.) */}
          {(() => {
            // If the member is holding the item that turns this Pokémon into
            // a form (a Mega Stone, Primal / Origin orb, an Arceus plate, a
            // fusion Key Item), show that form's sprite instead of the base
            // form's — the sprite follows the held item.
            const form =
              member.item && p?.forms
                ? p.forms.find((f) => f.form_item === member.item)
                : undefined;
            const src = form || p;
            const n = src?.sprites_by_gen || {};
            const s = src?.shiny_sprites_by_gen || {};
            const hasN = Object.keys(n).length > 0;
            const hasS = Object.keys(s).length > 0;
            const url =
              (game && hasN)
                ? (member.shiny && hasS ? s[game] || n[game] : n[game])
                : (member.shiny ? (src?.shiny_sprite || src?.sprite) : src?.sprite);
            // A form whose only art is the 3D HOME render (the Arceus plate
            // types, Silvally's memory types, …) gets the form's own animated
            // sprite instead, with no game picked. Newer Pokémon the repo has
            // no animated file for fall back to the HOME render.
            const animated = form && !game && url ? animatedFromHome(url) : '';
            return url ? (
              <span className="me-sprite-wrap" data-name={displayName}>
              <img
                key={animated || url}
                className={'me-sprite' + (member.shiny ? ' shiny' : '')}
                src={animated || url}
                alt={displayName}
                onLoad={(e) => { e.currentTarget.dataset.loaded = '1'; }}
                loading="lazy"
                decoding="sync"
                onError={(e) => {
                  if (animated && e.currentTarget.src !== url) {
                    e.currentTarget.src = url;
                  }
                }}
              />
              </span>
            ) : (
              <span className="me-sprite me-sprite-none" aria-hidden="true">{displayName}</span>
            );
          })()}
          {mainTypes.length > 0 && <TypeBadges types={mainTypes} />}
        </div>

        {/* The four selected moves (middle column, top). */}
        <table className="me-moves-table moves-table mon-moves">
            <thead>
              <tr>
                <th>Move</th>
                <th>Type</th>
                <th>Cat.</th>
                <th>Pow.</th>
                <th>Acc.</th>
                <th>PP</th>
                <th>Pri.</th>
              </tr>
            </thead>
            <tbody>
              {Array.from({ length: 4 }).map((_, i) => {
                const mv = selectedMoves[i];
                if (!mv) {
                  return (
                    <tr key={'slot-' + i} className="me-move-empty">
                      <td className="empty">—</td>
                      <td>—</td>
                      <td>—</td>
                      <td>—</td>
                      <td>—</td>
                      <td>—</td>
                      <td>—</td>
                    </tr>
                  );
                }
                const slug = mv.toLowerCase().replace(/\s+/g, '-');
                const m = meMeta[slug];
                return (
                  <tr key={mv}>
                    <td>
                      <Link
                        className="move-link"
                        to={'/moves?q=' + encodeURIComponent(slug)}
                        onClick={(e) => e.stopPropagation()}
                      >
                        {cap(mv)}
                      </Link>
                    </td>
                    <td>{m?.type ? <TypeBadge type={m.type} /> : '—'}</td>
                    <td>
                      {m?.category ? (
                        <span className={'mm-cat-' + m.category}>{cap(m.category)}</span>
                      ) : '—'}
                    </td>
                    <td>{m?.power == null ? '—' : m.power}</td>
                    <td>{m?.accuracy == null ? '—' : m.accuracy}</td>
                    <td>{m?.pp == null ? '—' : m.pp}</td>
                    <td>{m?.priority == null ? '—' : fmtPriority(m.priority)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>

        {/* The stat block (top of the right column): one row per stat with
            Base | IV | EV | Total. It sits at the top of the third column,
            beside the sprite and the four moves. Each row is tinted like the
            Pokémon page's stat list. */}
        <div className="me-stats">
          <table className="me-stats-table">
            <colgroup>
              <col className="col-stat" />
              <col className="col-base" />
              <col className="col-iv" />
              <col className="col-ev" />
              <col className="col-total" />
            </colgroup>
            <thead>
              <tr>
                <th>Stat</th>
                <th>Base</th>
                <th>IV</th>
                <th>EV</th>
                <th>Total</th>
              </tr>
            </thead>
            <tbody>
              {STAT_LABELS.map((label, i) => (
                <tr key={label} className={'me-stat-row stat-' + STAT_KEYS[i]}>
                  <td className="stat-name">{label}</td>
                  <td>{formStats ? formStats[i] : '—'}</td>
                  <td>
                    <NumberInput
                      className="iv-input"
                      min={0}
                      max={IV_MAX}
                      value={ivs[i]}
                      onStep={(v) => setIv(i, v)}
                      onChange={(e) => setIv(i, parseInt(e.target.value, 10) || 0)}
                      aria-label={label + ' IV'}
                    />
                  </td>
                  <td>
                    <div className="ev-slider">
                      <input
                        type="range"
                        min={0}
                        max={EV_MAX}
                        step={1}
                        value={evs[i]}
                        onChange={(e) => setEv(i, parseInt(e.target.value, 10))}
                        aria-label={label + ' EV (slider)'}
                      />
                      <input
                        type="text"
                        inputMode="numeric"
                        className="ev-value"
                        value={evs[i]}
                        onChange={(e) => {
                          const v = parseInt(e.target.value, 10);
                          setEv(i, Number.isFinite(v) ? v : 0);
                        }}
                        aria-label={label + ' EV (type)'}
                      />
                    </div>
                  </td>
                  <td
                    className={'stat-total' + (() => {
                      const m = natureModFor(member.nature, STAT_KEYS[i]);
                      return m > 1 ? ' nature-up' : m < 1 ? ' nature-down' : '';
                    })()}
                  >
                    {formStats
                      ? finalStat(
                          formStats[i], ivs[i], evs[i], level,
                          STAT_KEYS[i], natureModFor(member.nature, STAT_KEYS[i]),
                        )
                      : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Second row, left column: the gender button and the nature
            dropdown side by side (the nature select shrinks to share the
            column; no label — just the dropdown). The gender button swaps
            the male/female render (locked to a single sex for a one-gender
            / genderless species). */}
        {/* Left column, under the sprite: the gender button + the nature
            dropdown (in that order). */}
        <div className="me-nature-cell">
          {/* §35: a genderless Pokémon has no gender button; the nature
              dropdown then spans the whole cell. */}
          {!genderless && (
          <button
            type="button"
            className={
              'me-gender' +
              (genderLocked ? ' locked' : '') +
              (genderless ? '' : effectiveGender === 'female' ? ' female' : ' male')
            }
            onClick={toggleGender}
            disabled={genderLocked}
            title={
              genderless
                ? 'Genderless'
                : genderLocked
                  ? (effectiveGender === 'female' ? 'Female only' : 'Male only')
                  : effectiveGender === 'female'
                    ? 'Female — click for male'
                    : 'Male — click for female'
            }
            aria-pressed={effectiveGender === 'female'}
          >
            {effectiveGender === 'female' ? '♀' : '♂'}
          </button>
          )}
          <div className="me-nature">
            <div
              className={'me-ability' + (natureOpen ? ' open' : '')}
              ref={natureRef}
            >
              <button
                type="button"
                className="me-ability-trigger"
                onClick={() => setNatureOpen((o) => !o)}
                aria-haspopup="listbox"
                aria-expanded={natureOpen}
              >
                <span className="me-ability-name">
                  <span className="me-ability-name-text">
                    {NATURES.find((n) => n.slug === nature)?.label || 'Neutral'}
                  </span>
                </span>
                <span className="me-ability-caret" aria-hidden="true" />
              </button>
              {natureOpen && (
                <div className="me-ability-list me-nature-list" role="listbox">
                  <button
                    type="button"
                    role="option"
                    aria-selected={!nature}
                    className={'me-ability-option' + (!nature ? ' on' : '')}
                    onClick={() => { setNature(''); setNatureOpen(false); }}
                  >
                    <span className="me-ability-name">
                      <span className="me-ability-name-text">Neutral</span>
                    </span>
                    <span className="me-ability-effect-text">
                      No nature: no stat is raised or lowered.
                    </span>
                  </button>
                  {NATURES.map((n) => (
                    <button
                      key={n.slug}
                      type="button"
                      role="option"
                      aria-selected={n.slug === nature}
                      className={
                        'me-ability-option' + (n.slug === nature ? ' on' : '')
                      }
                      onClick={() => { setNature(n.slug); setNatureOpen(false); }}
                    >
                      <span className="me-ability-name">
                        <span className="me-ability-name-text">{n.label}</span>
                      </span>
                      <span className="me-ability-effect-text">{natureDesc(n)}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Middle column, under the four moves: the ability dropdown — or, in
            Anything goes, a search over every ability. */}
        {anythingGoes && allAbilities.length > 0 ? (
          <div className="me-ability-field">
            <NameSearchBox
              key={name + ':' + ability}
              items={allAbilities}
              kind="ability"
              placeholder="Search an ability…"
              initialValue={ability}
              onSearch={(n) => {
                const known = abilities.find((a) => a.name === n);
                patch({ ability: n, hidden: known ? known.hidden : false });
              }}
            />
          </div>
        ) : (
        <div className="me-ability-field">
            <div
              className={'me-ability' + (abilityOpen ? ' open' : '')}
              ref={abilityRef}
            >
              <button
                type="button"
                className="me-ability-trigger"
                onClick={() => setAbilityOpen((o) => !o)}
                aria-haspopup="listbox"
                aria-expanded={abilityOpen}
              >
                <span className="me-ability-name">
                  <span className="me-ability-name-text">
                    {cap(abilities.find((a) => a.name === ability)?.name || ability)}
                  </span>
                  {abilities.find((a) => a.name === ability)?.hidden && (
                    <span className="hidden-tag">Hidden</span>
                  )}
                </span>
                <span className="me-ability-caret" aria-hidden="true" />
              </button>
              {abilityOpen && (
                <div className="me-ability-list" role="listbox">
                  {abilities.map((a) => (
                    <button
                      key={a.name}
                      type="button"
                      role="option"
                      aria-selected={a.name === ability}
                      className={
                        'me-ability-option' + (a.name === ability ? ' on' : '')
                      }
                      onClick={() => {
                        patch({ ability: a.name, hidden: a.hidden });
                        setAbilityOpen(false);
                      }}
                    >
                      <span className="me-ability-name">
                        <span className="me-ability-name-text">{cap(a.name)}</span>
                        {a.hidden && <span className="hidden-tag">Hidden</span>}
                      </span>
                      {a.effect && (
                        <span className="me-ability-effect-text">{a.effect}</span>
                      )}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        <div className="me-field me-item-field">
          <NameSearchBox
            key={(game || 'all') + (anythingGoes ? ':ag' : '')}
            items={pickerItems}
            kind="item"
            filterFields={itemFilterFields}
            descFor={(n) => itemEffects[n]}
            placeholder="Search an item…"
            initialValue={member.item || ''}
            onSearch={setItem}
            onClear={() => {
              if (member.item) setItem('');
            }}
          />
        </div>

        {/* The moves the Pokémon can learn: a full-width row under the three
            columns, spanning the whole background. */}
        <div className="me-field me-moves-learn">
          <div className="me-moves-form search-form">
            <FilterBar
              key={name}
              kind="move"
              fields={moveFields}
              items={moves.map((m) => ({ name: m.slug }))}
              onChange={onMoveFilter}
            />
            <input
              type="text"
              className="me-move-filter"
              placeholder={loading ? 'Loading moves…' : 'Filter moves…'}
              value={moveQuery}
              onChange={(e) => setMoveQuery(e.target.value)}
            />
            <button type="button" className="me-move-search search-submit">Search</button>
          </div>
          <div className="me-move-list">
            {loading && <div className="me-empty">Loading this Pokémon's moves…</div>}
            {!loading && filteredMoves.length === 0 && (
              <div className="me-empty">No moves match.</div>
            )}
            {!loading && filteredMoves.length > 0 && (
              <table className="me-pick-table moves-table">
                <thead>
                  <tr>
                    <th className="me-pick-choose"></th>
                    <th>Move</th>
                    <th>Type</th>
                    <th>Cat.</th>
                    <th>Power</th>
                    <th>Acc.</th>
                    <th>PP</th>
                    <th>Pri.</th>
                  </tr>
                </thead>
                <tbody ref={pickVr.ref}>
                  <RowSpacer height={pickVr.padTop} cols={8} />
                  {filteredMoves.slice(pickVr.first, pickVr.last).map((mv) => {
                    const on = selectedMoves.includes(mv.name);
                    const full = !on && selectedMoves.length >= 4;
                    const m = meMeta[mv.name.toLowerCase().replace(/\s+/g, '-')];
                    return (
                      <tr
                        key={mv.name}
                        data-vrow
                        className={
                          'me-pick-row' +
                          (on ? ' on' : '') +
                          (full ? ' full' : '')
                        }
                        title={mv.level || undefined}
                        onClick={() => { if (!full) toggleMove(mv.name); }}
                      >
                        <td className="me-pick-choose">
                          <input
                            type="checkbox"
                            checked={on}
                            disabled={full}
                            aria-label={(on ? 'Remove ' : 'Add ') + cap(mv.name)}
                            onClick={(e) => e.stopPropagation()}
                            onChange={() => toggleMove(mv.name)}
                          />
                        </td>
                        <td>
                          <Link
                            className="move-link"
                            to={
                              '/moves?q=' +
                              encodeURIComponent(
                                mv.name.toLowerCase().replace(/\s+/g, '-'),
                              )
                            }
                            onClick={(e) => e.stopPropagation()}
                          >
                            {cap(mv.name)}
                          </Link>
                        </td>
                        <td>{m?.type ? <TypeBadge type={m.type} /> : '—'}</td>
                        <td>
                          {m?.category ? (
                            <span className={'mm-cat-' + m.category}>
                              {cap(m.category)}
                            </span>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td>{m?.power == null ? '—' : m.power}</td>
                        <td>{m?.accuracy == null ? '—' : m.accuracy}</td>
                        <td>{m?.pp == null ? '—' : m.pp}</td>
                        <td>{m?.priority == null ? '—' : fmtPriority(m.priority)}</td>
                      </tr>
                    );
                  })}
                  <RowSpacer height={pickVr.padBottom} cols={8} />
                </tbody>
              </table>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// Fetch move metadata in chunks for a fixed list of move slugs.
function useMoveMeta(slugs: string[], game = ''): Record<string, MoveMeta> {
  const [meta, setMeta] = useState<Record<string, MoveMeta>>({});
  const asked = useRef<Record<string, boolean>>({});
  const askedGame = useRef(game);
  const key = slugs.join(',') + '|' + game;
  useEffect(() => {
    // a different game has different power / accuracy / PP: start over
    if (askedGame.current !== game) {
      askedGame.current = game;
      asked.current = {};
      setMeta({});
    }
    const missing = slugs.filter((s) => s && !asked.current[s]);
    if (!missing.length) return;
    // No cancel-on-cleanup: a reply is still valid after the list changed,
    // and dropping it left those moves marked "asked" but never filled in
    // (blank rows). Only a reply for an older game is ignored.
    const forGame = game;
    for (let i = 0; i < missing.length; i += CHUNK) {
      const chunk = missing.slice(i, i + CHUNK);
      chunk.forEach((n) => { asked.current[n] = true; });
      api
        .moveMeta(chunk, game)
        .then((d) => {
          if (askedGame.current !== forGame) return;
          setMeta((prev) => {
            const next = { ...prev };
            for (const n of chunk) {
              if (d.moves[n]) next[n] = d.moves[n];
              else delete asked.current[n];
            }
            return next;
          });
        })
        .catch(() => {
          if (askedGame.current !== forGame) return;
          chunk.forEach((n) => { delete asked.current[n]; });
        });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return meta;
}
