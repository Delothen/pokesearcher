import {
  useCallback, useEffect, useMemo, useRef, useState,
} from 'react';
import { Link, useSearchParams } from 'react-router';
import {
  api,
  type AbilityDetail,
  type CompareResult,
  type ItemDetail,
  type MoveDetail,
  type NatureDetail,
  type PokemonEntry,
  type PokemonDetail,
} from '../api/client';
import {
  cap, fmtPriority, GAME_GEN,
  gameHasShiny,
  genderForm,
  pageMemory,
  spriteChain,
} from '../lib/shared';
import { noAbilitiesFor, zaPassive } from '../lib/abilities';
import { WIDEST_GAME_LABEL, ANYTHING_GOES } from '../lib/games';
import { FilterBar } from '../components/FilterBar';
import { TypeBadge } from '../components/TypeBadge';
import { TypeChart } from '../components/TypeChart';
import { MovesTable, type MoveRow } from '../components/MovesTable';
import { SaveToggle } from '../components/SaveToggle';
import { FitTitle } from '../components/FitTitle';
import { LastSearchChip } from '../components/LastSearchChip';
import { useAuth } from '../context/AuthContext';
import { compareLastName, readCompare, writeCompare } from '../lib/lastSearch';
import { pksScore } from '../lib/suggest';
import { pokemonDisplayName, slugLabel } from '../lib/slugLabel';
import '../styles/pages/Compare.css';

type Mode = 'pokemon' | 'move' | 'ability' | 'item' | 'nature';

type Nat = NonNullable<NatureDetail['nature']>;
interface NatResult { a: Nat | null; b: Nat | null; same: boolean }

const MODES: { key: Mode; label: string }[] = [
  { key: 'pokemon', label: 'Pokémon' },
  { key: 'move', label: 'Moves' },
  { key: 'ability', label: 'Abilities' },
  { key: 'item', label: 'Items' },
  { key: 'nature', label: 'Natures' },
];

// Natures are named like abilities ("Adamant"); slugLabel has no nature kind.
const nameKind = (m: Mode) => (m === 'nature' ? 'ability' : m);

interface SugItem {
  name: string;
  sprite?: string;
  sprite_3d?: boolean;
  sprite_sm?: string;
  sprite_sm_alt?: string;
  sprite_alt?: string;
}

export function ComparePage() {
  const [params, setSearchParams] = useSearchParams();
  const mode = (params.get('mode') || 'pokemon') as Mode;
  const a = params.get('a') || '';
  const b = params.get('b') || '';

  const [allP, setAllP] = useState<PokemonEntry[]>([]);
  const [allM, setAllM] = useState<string[]>([]);
  const [allA, setAllA] = useState<string[]>([]);
  const [allI, setAllI] = useState<string[]>([]);
  const [allN, setAllN] = useState<string[]>([]);
  const [natRes, setNatRes] = useState<NatResult | null>(null);
  const { recordLastSearch } = useAuth();
  const [inpA, setInpA] = useState(a);
  const [inpB, setInpB] = useState(b);
  const [result, setResult] = useState<CompareResult | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    api.pokemonList().then((d) => setAllP(d.slice().sort((x, y) => x.name.localeCompare(y.name)))).catch(() => {});
    api.moveList().then(setAllM).catch(() => {});
    api.abilityList().then(setAllA).catch(() => {});
    api.itemList().then(setAllI).catch(() => {});
    api.natureList().then((d) => setAllN(d.slice().sort((x, y) => x.localeCompare(y)))).catch(() => {});
  }, []);

  // Coming back to /compare with nothing in the URL: restore the last
  // comparison from this browser session.
  useEffect(() => {
    if (params.get('a') || params.get('b') || params.get('mode')) return;
    const saved = readCompare();
    if (saved) {
      setSearchParams(
        saved.mode === 'pokemon'
          ? { a: saved.a, b: saved.b }
          : { mode: saved.mode, a: saved.a, b: saved.b },
        { replace: true },
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The URL (?mode=&a=&b=) is the source of truth: it survives a refresh and
  // is what Favourites links to, so every change of it runs the comparison.
  useEffect(() => {
    if (!a || !b) return;
    let cancelled = false;
    setInpA(a);
    setInpB(b);
    setLoading(true);
    if (mode === 'nature') {
      setResult(null);
      Promise.all([api.nature(a), api.nature(b)])
        .then(([x, y]) => {
          if (cancelled) return;
          const na = x.nature || null;
          const nb = y.nature || null;
          setNatRes({ a: na, b: nb, same: !!na && !!nb && na.name === nb.name });
        })
        .catch(() => { if (!cancelled) setNatRes({ a: null, b: null, same: false }); })
        .finally(() => { if (!cancelled) setLoading(false); });
    } else {
      setNatRes(null);
      api
        .compare(mode, a, b)
        .then((r) => { if (!cancelled) setResult(r); })
        .catch(() => { if (!cancelled) setResult(null); })
        .finally(() => { if (!cancelled) setLoading(false); });
    }
    return () => { cancelled = true; };
  }, [mode, a, b]);

  const runCompare = (ma: string, mb: string) => {
    if (!ma || !mb) return;
    writeCompare({ mode, a: ma, b: mb });
    recordLastSearch({ kind: 'compare', name: compareLastName(mode, ma, mb) });
    setSearchParams(
      mode === 'pokemon' ? { a: ma, b: mb } : { mode, a: ma, b: mb },
      { replace: true },
    );
  };

  // Switching tabs clears the inputs and starts a fresh filter bar.
  const setMode = (m: Mode) => {
    setInpA('');
    setInpB('');
    setResult(null);
    setNatRes(null);
    setLoading(false);
    writeCompare(null);
    // The mode lives in the URL (?mode=), so write it there.
    setSearchParams(m === 'pokemon' ? {} : { mode: m });
  };

  // What the filter bar leaves of the current mode's list (tagged with the
  // mode so a stale list is never shown after switching tabs).
  const [filtered, setFiltered] = useState<{ mode: string; list: SugItem[] } | null>(null);
  // The item search starts on the selected game (none for All games / Anything goes).
  const [startGame] = useState(() => {
    const g = pageMemory.get('game');
    return g && g !== ANYTHING_GOES ? { game: g } : undefined;
  });

  const sugList: SugItem[] = useMemo(() => {
    if (mode === 'pokemon')
      return allP.map((p) => ({
        name: p.name,
        sprite: p.sprite,
        sprite_3d: p.sprite_3d,
        sprite_sm: p.sprite_sm,
        sprite_sm_alt: p.sprite_sm_alt,
        sprite_alt: p.sprite_alt,
      }));
    if (mode === 'move') return allM.map((n) => ({ name: n }));
    if (mode === 'ability') return allA.map((n) => ({ name: n }));
    if (mode === 'nature') return allN.map((n) => ({ name: n }));
    return allI.map((n) => ({ name: n }));
  }, [mode, allP, allM, allA, allI, allN]);

  const shownList = filtered && filtered.mode === mode ? filtered.list : sugList;

  // The boxes show display names ("Mega Abomasnow"); turn what is typed back
  // into the underlying name before comparing.
  const resolveName = (v: string) => {
    const t = v.trim().toLowerCase();
    const hit = sugList.find(
      (i) => i.name.toLowerCase() === t || slugLabel(i.name, nameKind(mode)).toLowerCase() === t,
    );
    return hit ? hit.name : v.trim();
  };

  const placeholderFor = (side: string) => {
    const label =
      mode === 'move' ? 'Move' : mode === 'ability' ? 'Ability' : mode === 'item' ? 'Item' : mode === 'nature' ? 'Nature' : 'Pokémon';
    return label + ' ' + side;
  };

  const okNat = natRes && natRes.a && natRes.b && !natRes.same ? natRes : null;
  const okRes = result && !result.same && !result.not_found ? result : null;
  const favA = okNat ? okNat.a!.name : okRes?.a || '';
  const favB = okNat ? okNat.b!.name : okRes?.b || '';
  const favKey = !favA
    ? ''
    : mode === 'pokemon'
      ? favA + '~' + favB
      : mode + ':' + favA + '~' + favB;
  const favName = favA ? favA + ' vs ' + favB : '';

  return (
    <section className="search-section compare-page">
      <div className="compare-head">
        <h1>Compare</h1>
        <div className="compare-top">
          <div className="sub-tabs" role="tablist">
            {MODES.map((m) => (
              <button
                key={m.key}
                type="button"
                role="tab"
                aria-selected={mode === m.key}
                className={'sub-tab' + (mode === m.key ? ' active' : '')}
                onClick={() => setMode(m.key)}
              >
                {m.label}
              </button>
            ))}
          </div>
          <div className="fav-slot">
            {favKey && (
              <SaveToggle
                kind="compare"
                id={favKey}
                name={favName}
              />
            )}
          </div>
        </div>
      </div>

      <div className="search-wrapper">
        <form
          className="search-form compare-form"
          onSubmit={(e) => {
            e.preventDefault();
            runCompare(resolveName(inpA), resolveName(inpB));
          }}
        >
          <FilterBar
            key={mode}
            kind={mode}
            items={sugList}
            defaults={mode === 'item' ? startGame : undefined}
            onChange={(list) => setFiltered({ mode, list })}
          />
          <CompareInput
            key={'a' + mode}
            value={inpA}
            onChange={setInpA}
            onPick={(n) => {
              setInpA(n);
              runCompare(n, resolveName(inpB));
            }}
            placeholder={placeholderFor('A')}
            items={shownList}
            showSprite={mode === 'pokemon'}
            kind={nameKind(mode)}
          />
          <span className="vs">vs</span>
          <CompareInput
            key={'b' + mode}
            value={inpB}
            onChange={setInpB}
            onPick={(n) => {
              setInpB(n);
              runCompare(resolveName(inpA), n);
            }}
            placeholder={placeholderFor('B')}
            items={shownList}
            showSprite={mode === 'pokemon'}
            kind={nameKind(mode)}
          />
          <button type="submit">Compare</button>
        </form>
      </div>

      <LastSearchChip
        kind="compare"
        visible={!loading && !result && !natRes && !a && !b}
      />
      {loading && <p className="empty">Comparing…</p>}
      {!loading && result?.same && (
        <p className="empty">
          Pick two different{' '}
          {mode === 'move'
            ? 'moves'
            : mode === 'ability'
              ? 'abilities'
              : mode === 'item'
                ? 'items'
                : mode === 'nature'
                  ? 'natures'
                  : 'Pokémon'}{' '}
          to compare.
          {mode === 'pokemon' &&
            ' A Pokémon can be compared with its Mega form.'}
        </p>
      )}
      {!loading && result?.not_found && (
        <p className="empty">
          Couldn’t find {(result.missing || []).map((n) => '“' + n + '”').join(' or ')}
          {' '}as a{' '}
          {mode === 'move'
            ? 'move'
            : mode === 'ability'
              ? 'ability'
              : mode === 'item'
                ? 'battle item'
                : 'Pokémon'}
          . Check the spelling, or pick a name from the suggestions.
        </p>
      )}

      {!loading && natRes?.same && (
        <p className="empty">Pick two different natures to compare.</p>
      )}
      {!loading && natRes && (!natRes.a || !natRes.b) && (
        <p className="empty">
          Couldn’t find{' '}
          {[!natRes.a && a, !natRes.b && b]
            .filter(Boolean)
            .map((n) => '“' + slugLabel(String(n), 'ability') + '”')
            .join(' or ')}{' '}
          as a nature. Check the spelling, or pick a name from the suggestions.
        </p>
      )}
      {okNat && (
        <div className="compare-grid">
          <NatureCard n={okNat.a!} />
          <NatureCard n={okNat.b!} />
        </div>
      )}
      {result?.pa && result.pb && (
        <div className="compare-grid">
          <CompareCard key={result.pa.name} p={result.pa} side="a" chart={result.type_chart || {}} onSwap={(n) => runCompare(n, b)} />
          <CompareCard key={result.pb.name} p={result.pb} side="b" chart={result.type_chart || {}} onSwap={(n) => runCompare(a, n)} />
        </div>
      )}
      {result?.ma && result.mb && (
        <div className="compare-grid">
          <MoveCard m={result.ma} side="a" />
          <MoveCard m={result.mb} side="b" />
        </div>
      )}
      {result?.abil_a && result.abil_b && (
        <div className="compare-grid">
          <AbilityCard ab={result.abil_a} side="a" />
          <AbilityCard ab={result.abil_b} side="b" />
        </div>
      )}
      {result?.item_a && result.item_b && (
        <div className="compare-grid">
          <ItemCard it={result.item_a} side="a" />
          <ItemCard it={result.item_b} side="b" />
        </div>
      )}
    </section>
  );
}

// One search input with a live suggestion dropdown (the Pokémon ones show a
// sprite; the others are text-only).
function CompareInput({
  value,
  onChange,
  onPick,
  placeholder,
  items,
  showSprite,
  kind,
}: {
  value: string;
  onChange: (v: string) => void;
  onPick: (name: string) => void;
  placeholder: string;
  items: SugItem[];
  showSprite: boolean;
  kind: 'pokemon' | 'move' | 'ability' | 'item';
}) {
  const [matches, setMatches] = useState<SugItem[]>([]);
  const [show, setShow] = useState(false);
  const [active, setActive] = useState(-1);
  const ref = useRef<HTMLDivElement>(null);

  const render = useCallback(
    (q: string) => {
      const scored = items
        .map((p) => ({ p, s: pksScore(p.name, q) }))
        .filter((x) => x.s > 0)
        .sort((x, y) => y.s - x.s);
      const seen: Record<string, boolean> = {};
      const out: SugItem[] = [];
      for (const { p } of scored) {
        if (seen[p.name]) continue;
        seen[p.name] = true;
        out.push(p);
        if (out.length >= 30) break;
      }
      setMatches(out);
    },
    [items],
  );

  useEffect(() => {
    render(value.trim());
  }, [value, items, render]);

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node))
        setShow(false);
    };
    document.addEventListener('click', onDoc);
    return () => document.removeEventListener('click', onDoc);
  }, []);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setShow(true);
      setActive((i) => (matches.length ? (i + 1) % matches.length : -1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((i) =>
        matches.length ? (i - 1 + matches.length) % matches.length : -1);
    } else if (e.key === 'Enter') {
      if (active >= 0 && matches[active]) {
        e.preventDefault();
        onPick(matches[active].name);
      }
    } else if (e.key === 'Escape') {
      setShow(false);
    }
  };

  return (
    <div className="sug-wrap" ref={ref}>
      <input
        type="text"
        value={
          items.some((i) => i.name === value) ? slugLabel(value, kind) : value
        }
        placeholder={placeholder}
        autoComplete="off"
        required
        onChange={(e) => {
          onChange(e.target.value);
          setShow(true);
          setActive(-1);
        }}
        onFocus={() => {
          if (!value.trim() && items.length) setShow(true);
        }}
        onKeyDown={onKeyDown}
      />
      <div className="suggestions" style={{ display: show ? 'block' : 'none' }}>
        {matches.length === 0 ? (
          <div className="suggestion-empty">No matches.</div>
        ) : (
          matches.map((p, i) => (
            <div
              key={p.name}
              className={'suggestion-item' + (i === active ? ' suggestion-active' : '')}
              onMouseDown={(e) => {
                e.preventDefault();
                onPick(p.name);
              }}
            >
              {showSprite && (p.sprite_sm || p.sprite) && (
                <img
                  src={p.sprite_sm || p.sprite}
                  alt=""
                  loading="lazy"
                  decoding="sync"
                  className={p.sprite_sm ? 'sprite-pixel' : p.sprite_3d ? 'sprite-3d' : ''}
                  onError={(e) =>
                    spriteChain(e.currentTarget, p.sprite_sm ? p.sprite_sm_alt : p.sprite_alt)}
                />
              )}
              <span>{slugLabel(p.name, kind)}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

// ---- the Pokémon side of a comparison -------------------------------------

// Alcremie's 60+ cosmetic forms (and Gigantamax) aren't offered on Compare.
const NO_FORMS: NonNullable<NonNullable<PokemonDetail['pokemon']>['forms']> = [];

function CompareCard({
  p,
  side,
  chart,
  onSwap,
}: {
  p: NonNullable<PokemonDetail['pokemon']>;
  side: 'a' | 'b';
  chart: Record<string, Record<string, number>>;
  onSwap?: (name: string) => void;
}) {
  const [gen, setGen] = useState(p.default_game || '');
  const [shinyPref, setShinyOn] = useState(
    () => localStorage.getItem('pks-shiny') === '1',
  );
  // a game with no shinies (generation I) always shows the normal sprite
  const shinyOn = shinyPref && gameHasShiny(gen);
  const [femaleOn, setFemaleOn] = useState(
    () => localStorage.getItem('pks-female') === '1',
  );
  const [formIdx, setFormIdx] = useState(-1);
  const forms = /^alcremie(-|$)/.test(p.name) ? NO_FORMS : (p.forms || []);

  const gnum = GAME_GEN[gen] || 0;
  const gp = useMemo(() => genderPair(forms), [forms]);
  const gf = genderForm(p.name);

  const activeForm = formIdx >= 0 && forms[formIdx] ? forms[formIdx] : null;
  const formName = activeForm?.name ?? p.name;
  const displayName = pokemonDisplayName(formName);

  const m = {
    n: (activeForm?.sprites_by_gen ?? p.sprites_by_gen) || {},
    s: (activeForm?.shiny_sprites_by_gen ?? p.shiny_sprites_by_gen) || {},
    nd: activeForm?.sprite ?? p.sprite ?? '',
    sd: activeForm?.shiny_sprite ?? p.shiny_sprite ?? '',
    fn: (activeForm?.female_sprites_by_gen ?? p.female_sprites_by_gen) || {},
    fs:
      (activeForm?.shiny_female_sprites_by_gen ??
        p.shiny_female_sprites_by_gen) ||
      {},
    fnd: activeForm?.female_sprite ?? p.female_sprite ?? '',
    fsd: activeForm?.shiny_female_sprite ?? p.shiny_female_sprite ?? '',
    types: activeForm?.types ?? p.types ?? [],
    stats: activeForm?.stats ?? p.stats ?? [],
    abilities: activeForm?.abilities ?? p.abilities ?? [],
    games: (activeForm?.games ?? p.games) || [],
  };

  const hasFemale =
    Object.keys(m.fn).length > 0 ||
    !!m.fnd ||
    Object.keys(m.fs).length > 0 ||
    !!m.fsd;
  const femaleHere = (() => {
    const perGame = Object.keys(m.fn).length > 0 || Object.keys(m.fs).length > 0;
    if (gen && perGame)
      return !!(m.fn[gen] || m.fs[gen]);
    return hasFemale;
  })();
  // PokeAPI gender_rate: chance of female in eighths (-1 genderless,
  // 0 male-only, 8 female-only). Every Pokémon with a gender gets the button;
  // a single-gender species is locked to its sex.
  const genderRate = p.gender_rate;
  const showGender = !!gp || !!gf || genderRate !== -1;
  const genderLocked = !gp && !gf && (genderRate === 0 || genderRate === 8);
  const femaleSel = gf
    ? gf.female
    : gp
    ? /-female$/.test(formName)
    : genderRate === 8
      ? true
      : genderRate === 0
        ? false
        : femaleOn;
  const femaleActive = gf
    ? false
    : gp
    ? /-female$/.test(formName)
    : femaleSel && femaleHere;

  const spriteMaps = () =>
    femaleActive
      ? { n: m.fn, s: m.fs, nd: m.fnd, sd: m.fsd }
      : { n: m.n, s: m.s, nd: m.nd, sd: m.sd };
  const mm = spriteMaps();
  const hasGameSprites = Object.keys(mm.n).length > 0;
  const hasGameShinies = Object.keys(mm.s).length > 0;
  const spriteMissing =
    !!(gen && hasGameSprites && !mm.n[gen]);
  const shinyMissing =
    shinyOn &&
    !((gen && hasGameShinies) ? mm.s[gen] : mm.sd);
  const url =
    (shinyOn && ((gen && hasGameShinies) ? mm.s[gen] : mm.sd)) ||
    (gen && hasGameSprites ? mm.n[gen] : '') ||
    (shinyOn ? mm.sd : '') ||
    mm.nd;
  const missing = spriteMissing || shinyMissing;

  // facts for the selected game (types / stats / abilities with history)
  const genNum = gnum;
  const past = <T extends { gen: number }>(h?: T[]) => {
    if (!genNum || !h) return null;
    let found: T | null = null;
    for (const e of h) {
      if (e.gen >= genNum && (!found || e.gen < found.gen)) found = e;
    }
    return found;
  };
  const tPast = past(p.types_history);
  const types = tPast ? tPast.types : m.types;
  const sPast = past(p.stats_history);
  const stats = (sPast ? sPast.stats : m.stats).map((s) => ({
    ...s,
    value: Number(s.value) || 0,
  }));
  const statTotal = stats.reduce((sum, s) => sum + (Number(s.value) || 0), 0);
  const abPast = past(p.abilities_history);
  let abilities = abPast ? abPast.abilities : m.abilities;
  if (genNum && genNum < 5)
    abilities = abilities.filter((a) => !a.is_hidden);

  const za = gen === 'legends-za' ? zaPassive(formName) : null;
  const noAbilities = noAbilitiesFor(gen, formName) && !za;

  // the moves for the active form (the base form uses the embedded list)
  const [moveRows, setMoveRows] = useState<MoveRow[]>([]);
  useEffect(() => {
    let cancelled = false;
    if (!activeForm && p.moves) {
      setMoveRows(
        p.moves.map((mv) => ({
          name: mv.name,
          vg: mv.version_group,
          level: mv.level_label,
        })),
      );
      return;
    }
    api
      .formMoves(formName)
      .then((d) => {
        if (cancelled) return;
        setMoveRows(
          (d.moves || []).map((r) => ({
            name: r[0],
            vg: r[1],
            level: r[2],
          })),
        );
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [formName]);

  const setGame = (vg: string) => setGen(vg);
  const setShiny = (on: boolean) => {
    setShinyOn(on);
    localStorage.setItem('pks-shiny', on ? '1' : '0');
  };
  const setFemale = (on: boolean) => {
    if (gf) {
      // separate Male / Female records: load the other one for this side
      if (on !== gf.female) onSwap?.(gf.other);
      return;
    }
    if (gp) {
      // male / female are separate forms: pick the matching one
      setFormIdx(on ? gp.female : gp.male);
      return;
    }
    setFemaleOn(on);
    localStorage.setItem('pks-female', on ? '1' : '0');
  };
  const setForm = (idx: number) => {
    setFormIdx(idx);
    const f = forms[idx];
    if (f && f.games && !f.games.some(([k]) => k === gen))
      setGen(f.games[0][0]);
  };

  const formOptions = forms
    .map((f, i) => ({
      key: String(i),
      label: (
        <>
          {f.icon ? (
            <img className="form-sprite" src={f.icon} alt="" loading="lazy" decoding="sync" />
          ) : null}
          <span className="form-label">{pokemonDisplayName(f.name)}</span>
        </>
      ),
      disabled:
        (gp &&
          (forms[gp.male]?.name === f.name ||
            forms[gp.female]?.name === f.name)) ||
        !!(gen && f.games && !f.games.some(([k]) => k === gen)),
    }));

  return (
    <article className="pokemon-card cmp-card" style={{ ['--cmp-rows' as string]: 6 }}>
      <section className="cmp-section cmp-controls">
        <div className="game-select-row cmp-game-row">
          <div className="toggle-row">
            <span className="game-select-wrap">
              <span className="game-select-sizer" aria-hidden="true">
                {WIDEST_GAME_LABEL}
              </span>
              <select
                className="game-select"
                aria-label="Game"
                value={gen}
                onChange={(e) => setGame(e.target.value)}
              >
                {m.games.map(([key, label]) => (
                  <option key={key} value={key}>{label}</option>
                ))}
              </select>
            </span>
            <SaveToggle
              kind="pokemon"
              game={gen}
              shiny={shinyOn}
              id={p.name}
              name={displayName}
              sprite={spriteMissing ? undefined : url}
            />
          </div>
        </div>
      </section>

      <section className="cmp-section cmp-head">
        <div className="pokemon-top">
          <div className="pokemon-head">
            <div className="pokemon-title-row cmp-title-row">
              <FitTitle text={displayName + (p.dex_number ?? p.id)}>
                <span>{displayName}</span>
                <span className="dex">#{p.dex_number ?? p.id}</span>
              </FitTitle>
            </div>
            <img
              className="pokemon-sprite"
              src={url}
              alt={cap(formName)}
              hidden={missing}
              decoding="sync"
              style={
                /\.webp(\?|$)/.test(url) ||
                /\/other\/home\//.test(url) ||
                gen === 'legends-za' ||
                gen === 'champions'
                  ? { imageRendering: 'auto' }
                  : { imageRendering: 'pixelated' }
              }
            />
            {missing && (
              <div className="no-shiny-sprite">
                {spriteMissing
                  ? 'No sprite for this game'
                  : femaleActive
                    ? 'No shiny female sprite for this game'
                    : 'No shiny sprite for this game'}
              </div>
            )}
            <div>
              <div className="types-col">
                <div className="types-row">
                  {showGender && (
                    <button
                      type="button"
                      className="game-btn form-btn gender-btn"
                      title={
                        genderLocked
                          ? (femaleSel ? 'Female only' : 'Male only')
                          : femaleSel
                            ? 'Female — click for male'
                            : 'Male — click for female'
                      }
                      aria-pressed={femaleSel}
                      disabled={genderLocked}
                      onClick={() => setFemale(!femaleSel)}
                    >
                      <span className={femaleSel ? 'gender-female' : 'gender-male'}>
                        {femaleSel ? '♀' : '♂'}
                      </span>
                    </button>
                  )}
                  <div className="types">
                    {types.map((t, i) => (
                      <TypeBadge key={i} type={t} />
                    ))}
                  </div>
                  {gameHasShiny(gen) && (
                    <button
                      type="button"
                      className={'game-btn form-btn shiny-btn' + (shinyOn ? ' active' : '')}
                      title={shinyOn ? 'Shiny on — click for normal' : 'Show shiny'}
                      aria-label="Shiny"
                      aria-pressed={shinyOn}
                      onClick={() => setShiny(!shinyOn)}
                    >
                      ✨
                    </button>
                  )}
                </div>
              </div>
              {forms.length > 0 && (
                <div
                  className="form-toggle"
                  role="group"
                  aria-label="Forms"
                >
                  <span className="form-toggle-label">Forms</span>
                  <button
                    type="button"
                    className={
                      'game-btn form-btn' +
                      (formIdx === -1 ? ' active' : '')
                    }
                    onClick={() => setForm(-1)}
                  >
                    <span className="form-label">Base</span>
                  </button>
                  {formOptions.map((o) => (
                    <button
                      key={o.key}
                      type="button"
                      disabled={o.disabled}
                      className={
                        'game-btn form-btn' +
                        (formIdx === Number(o.key) ? ' active' : '')
                      }
                      title={o.disabled ? 'Not in this game' : undefined}
                      onClick={() => setForm(Number(o.key))}
                    >
                      {o.label}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      </section>

      <section className="cmp-section cmp-stats cmp-stats-col">
        <h3>
          Stats{' '}
          <span className="stat-total">(Total: <span>{statTotal}</span>)</span>
        </h3>
        <ul className="stats">
          {stats.map((s) => (
            <li key={s.name} className={'stat-' + s.name}>
              <span>{s.label}</span>
              <b>{s.value}</b>
            </li>
          ))}
        </ul>
      </section>

      <section className="cmp-section abilities-section">
        <h3>Abilities</h3>
        <p className="empty no-abilities" hidden={!noAbilities}>
          Pokémon in this game have no abilities.
        </p>
        {za && (
          <div className="ability-list">
            <div className="ability-row passive">
              <span className="ability-name">{za.name}</span>
              <span className="ability-effect">{za.effect}</span>
            </div>
          </div>
        )}
        {!noAbilities && !za && (
          <div className="ability-list">
            {abilities.map((a) => (
              <Link
                key={a.name}
                className="ability-row"
                to={'/abilities?q=' + encodeURIComponent(a.name)}
              >
                <span className="ability-name">
                  {cap(a.name)}
                  {a.is_hidden && (
                    <span className="hidden-tag">Hidden</span>
                  )}
                </span>
                <span className="ability-effect">{a.effect}</span>
              </Link>
            ))}
          </div>
        )}
      </section>

      <MovesTable rows={moveRows} gen={gen} />

      <section className="cmp-section type-chart-section">
        <h3>Type chart</h3>
        <p className="tc-caption">Damage taken from each attacking type.</p>
        <TypeChart types={types} chart={chart} />
      </section>
    </article>
  );
}

// Indeedee / Basculegion / Meowstic… have Male and Female as separate forms.
function genderPair(
  forms: { name: string }[],
): { male: number; female: number } | null {
  for (let i = 0; i < forms.length; i++) {
    const m = /^(.+)-male$/.exec(forms[i].name || '');
    if (!m) continue;
    for (let j = 0; j < forms.length; j++) {
      if (forms[j].name === m[1] + '-female')
        return { male: i, female: j };
    }
  }
  return null;
}

// ---- the Move side ---------------------------------------------------------

function MoveCard({ m, side }: { m: NonNullable<MoveDetail['move']>; side: 'a' | 'b' }) {
  const [gen, setGen] = useState('');
  const games = m.games || [];
  useEffect(() => {
    setGen(games[0]?.key || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [m.name]);
  const g = games.find((x) => x.key === gen) || null;

  return (
    <article className="pokemon-card cmp-card" style={{ ['--cmp-rows' as string]: 4 }}>
      <section className="cmp-section cmp-controls">
        {games.length > 0 ? (
          <div className="game-select-row cmp-game-row">
            <div className="toggle-row">
              <span className="game-select-wrap">
                <span className="game-select-sizer" aria-hidden="true">
                  {WIDEST_GAME_LABEL}
                </span>
                <select
                  className="game-select"
                  aria-label="Game"
                  value={gen}
                  onChange={(e) => setGen(e.target.value)}
                >
                  {games.map((gg) => (
                    <option key={gg.key} value={gg.key}>{gg.label}</option>
                  ))}
                </select>
              </span>
              <SaveToggle
                kind="move"
                game={gen}
                id={String(m.id ?? m.name)}
                name={m.name}
              />
            </div>
          </div>
        ) : (
          <div className="toggle-row">
            <SaveToggle
              kind="move"
              game={gen}
              id={String(m.id ?? m.name)}
              name={m.name}
            />
          </div>
        )}
      </section>

      <section className="cmp-section cmp-head">
        <div className="pokemon-top">
          <div>
            <FitTitle text={m.name + m.id}>
              {cap(m.name)} <span className="dex">#{m.id}</span>
            </FitTitle>
            <div className="types">
              {(g?.type || m.type) ? (
                <TypeBadge type={(g?.type || m.type) as string} />
              ) : null}
            </div>
          </div>
        </div>
      </section>

      <section className="cmp-section cmp-stats">
        <h3>Stats</h3>
        <ul className="stats">
          <li>
            <span>Power</span>
            <b>{g ? g.power ?? '—' : m.power ?? '—'}</b>
          </li>
          <li>
            <span>Accuracy</span>
            <b>
              {g && g.accuracy != null
                ? g.accuracy + '%'
                : m.accuracy != null
                  ? m.accuracy + '%'
                  : '—'}
            </b>
          </li>
          <li>
            <span>PP</span>
            <b>{g ? g.pp ?? '—' : m.pp ?? '—'}</b>
          </li>
          <li>
            <span>Move type</span>
            <b className={'mm-cat-' + m.damage_class}>
              {m.damage_class ? cap(m.damage_class) : '—'}
            </b>
          </li>
          <li>
            <span>Priority</span>
            <b>{fmtPriority(m.priority)}</b>
          </li>
        </ul>
      </section>

      <section className="cmp-section move-effect-box">
        <h3>Effect</h3>
        <p className="move-effect">
          {m.effect || 'No effect text available.'}
        </p>
      </section>
    </article>
  );
}

// ---- the Ability side ------------------------------------------------------

function AbilityCard({
  ab,
  side,
}: {
  ab: NonNullable<AbilityDetail['ability']>;
  side: 'a' | 'b';
}) {
  const [gen, setGen] = useState('');
  const games = ab.games || [];
  useEffect(() => {
    setGen(games[0]?.key || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ab.name]);

  return (
    <article
      className="pokemon-card cmp-card cmp-ability"
      style={{ ['--cmp-rows' as string]: 3 }}
    >
      <section className="cmp-section cmp-controls">
        {games.length > 0 ? (
          <div className="game-select-row cmp-game-row">
            <div className="toggle-row">
              <span className="game-select-wrap">
                <span className="game-select-sizer" aria-hidden="true">
                  {WIDEST_GAME_LABEL}
                </span>
                <select
                  className="game-select"
                  aria-label="Game"
                  value={gen}
                  onChange={(e) => setGen(e.target.value)}
                >
                  {games.map((gg) => (
                    <option key={gg.key} value={gg.key}>{gg.label}</option>
                  ))}
                </select>
              </span>
              <SaveToggle
                kind="ability"
                game={gen}
                id={ab.name}
                name={ab.name}
              />
            </div>
          </div>
        ) : (
          <div className="toggle-row">
            <SaveToggle kind="ability" id={ab.name} name={ab.name} game={gen} />
          </div>
        )}
      </section>

      <section className="cmp-section cmp-head">
        <div className="pokemon-top">
          <div>
            <FitTitle text={ab.name + ab.id}>
              {cap(ab.name)} <span className="dex">#{ab.id}</span>
            </FitTitle>
          </div>
        </div>
      </section>

      <section className="cmp-section move-effect-box">
        <h3>Effect</h3>
        <p className="move-effect">{ab.effect || 'No effect text available.'}</p>
      </section>
    </article>
  );
}

// ---- the Item side ---------------------------------------------------------

function ItemCard({
  it,
  side,
}: {
  it: NonNullable<ItemDetail['item']>;
  side: 'a' | 'b';
}) {
  const [gen, setGen] = useState('');
  const [sprite, setSprite] = useState(it.sprite || '');
  const games = it.games || [];
  const where = it.where || {};
  const imgRef = useRef<HTMLImageElement>(null);

  useEffect(() => {
    setGen(games[0]?.key || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [it.name]);

  const g = games.find((x) => x.key === gen) || null;
  const w = where[gen] || null;

  const defaultCost = it.cost ? '₽' + it.cost : '—';
  let cost = defaultCost;
  if (w) {
    const c = w.cost || '';
    const na = /^n\/a$/i.test(c);
    const bp = w.bp || '';
    const vp = w.vp || '';
    if (gen === 'champions') {
      if (vp) cost = /\bVP\b/i.test(vp) ? vp : vp + ' VP';
      else cost = !c || na ? defaultCost : 'Not sold';
    } else if (c && !na) cost = c;
    else if (bp && (na || defaultCost === '—')) cost = bp;
    else cost = !c ? defaultCost : 'Not sold';
  }

  useEffect(() => {
    const img = imgRef.current;
    if (!img) return;
    const list =
      (g?.sprites && g.sprites.length ? g.sprites : []) ||
      (it.sprite ? [it.sprite] : []);
    if (!list.length) return;
    let i = 0;
    img.onerror = () => {
      i += 1;
      if (i < list.length) img.src = list[i];
      else img.onerror = null;
    };
    if (img.getAttribute('src') !== list[0]) img.src = list[0];
    setSprite(list[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gen]);

  return (
    <article
      className="pokemon-card cmp-card cmp-item"
      style={{ ['--cmp-rows' as string]: 5 }}
    >
      <section className="cmp-section cmp-controls">
        {games.length > 0 ? (
          <div className="game-select-row cmp-game-row">
            <div className="toggle-row">
              <span className="game-select-wrap">
                <span className="game-select-sizer" aria-hidden="true">
                  {WIDEST_GAME_LABEL}
                </span>
                <select
                  className="game-select"
                  aria-label="Game"
                  value={gen}
                  onChange={(e) => setGen(e.target.value)}
                >
                  {games.map((gg) => (
                    <option key={gg.key} value={gg.key}>{gg.label}</option>
                  ))}
                </select>
              </span>
              <SaveToggle
                kind="item"
                game={gen}
                id={it.name}
                name={it.name}
                sprite={sprite || undefined}
              />
            </div>
          </div>
        ) : (
          <div className="toggle-row">
            <SaveToggle
              kind="item"
              game={gen}
              id={it.name}
              name={it.name}
              sprite={sprite || undefined}
            />
          </div>
        )}
      </section>

      <section className="cmp-section cmp-head">
        <div className="pokemon-top">
          <div className="pokemon-head">
            {it.sprite && (
              <img
                ref={imgRef}
                className="pokemon-sprite item-sprite"
                src={sprite}
                alt={cap(it.name)}
              />
            )}
            <div>
              <FitTitle text={it.name}>{cap(it.name)}</FitTitle>
              <div className="types">
                {it.category && (
                  <span className="type-badge">{cap(it.category)}</span>
                )}
                {(it.tags || []).map((t) => (
                  <span
                    key={t.key}
                    className={'type-badge item-tag item-tag-' + t.key}
                  >
                    {t.label}
                  </span>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="cmp-section cmp-stats">
        <h3>Stats</h3>
        <ul className="stats">
          <li>
            <span>Cost</span>
            <b>{cost}</b>
          </li>
          {w && w.sell && !/^n\/a$/i.test(w.sell) && (
            <li>
              <span>Sell price</span>
              <b>{w.sell}</b>
            </li>
          )}
          <li>
            <span>Fling power</span>
            <b>{it.fling_power != null ? it.fling_power : '—'}</b>
          </li>
        </ul>
      </section>

      <section className="cmp-section move-effect-box">
        <h3>Effect</h3>
        <p className="move-effect">{it.effect || 'No effect text available.'}</p>
      </section>
    </article>
  );
}

// ---- the Nature side -------------------------------------------------------

function NatureCard({ n }: { n: Nat }) {
  return (
    <article
      className="pokemon-card cmp-card cmp-nature"
      style={{ ['--cmp-rows' as string]: 3 }}
    >
      <section className="cmp-section cmp-controls">
        <div className="toggle-row">
          <SaveToggle kind="nature" id={n.name} name={slugLabel(n.name, 'ability')} />
        </div>
      </section>

      <section className="cmp-section cmp-head">
        <FitTitle text={n.name}>{slugLabel(n.name, 'ability')}</FitTitle>
      </section>

      <section className="cmp-section nature-effect-box">
        <h3>Effect</h3>
        <div className="nature-stats">
          {n.boost ? (
            <span className="nature-stat nature-stat-up">↑ {n.boost} +10%</span>
          ) : (
            <span className="nature-stat nature-stat-none">No stat raised</span>
          )}
          {n.decrease ? (
            <span className="nature-stat nature-stat-down">↓ {n.decrease} −10%</span>
          ) : (
            <span className="nature-stat nature-stat-none">No stat lowered</span>
          )}
        </div>
        <p className="move-effect">{n.description}</p>
      </section>
    </article>
  );
}
