import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router';
import {
  api,
  type Ability,
  type GameInfo,
  type PokemonDetail,
  type PokemonEntry,
  type Stat,
} from '../api/client';
import {
  cap, GAME_ORDER, pageMemory, shinySprite, spriteChain,
  genderForm,
} from '../lib/shared';
import { transferNote, WIDEST_GAME_LABEL } from '../lib/games';
import { pokemonDisplayName } from '../lib/slugLabel';
import { phStyle, markLoaded } from '../lib/spritePlaceholder';
import { noAbilitiesFor, zaPassive, demoGiftAbility } from '../lib/abilities';
import { SearchBox } from '../components/SearchBox';
import { LastSearchChip } from '../components/LastSearchChip';
import { useAuth } from '../context/AuthContext';
import { TypeBadge } from '../components/TypeBadge';
import { TypeChart } from '../components/TypeChart';
import { MovesTable, type MoveRow } from '../components/MovesTable';
import { EvolutionTree, noEvoLine, partnerEvolutionTree, sectionTitle, type EvolutionTree as EvoTree } from '../components/EvolutionTree';
import { FormToggle } from '../components/GameButtons';
import { SaveToggle } from '../components/SaveToggle';
import '../styles/pages/Home.css';

export function HomePage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const q = params.get('q') || '';
  const wantGame = params.get('game') || pageMemory.get('game');

  const [list, setList] = useState<PokemonEntry[]>([]);
  const [detail, setDetail] = useState<PokemonDetail | null>(null);
  const [loading, setLoading] = useState(false);

  // The list powers the search-box suggestions.
  useEffect(() => {
    api
      .pokemonList()
      .then((d) => setList(d.sort((a, b) => a.name.localeCompare(b.name))))
      .catch(() => {});
  }, []);

  // Fetch the detail whenever the search term changes.
  useEffect(() => {
    if (!q) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .pokemon(q)
      .then((d) => {
        if (cancelled) return;
        // A different Pokémon than last time: forget the previous game / form
        // so it opens on its own newest game (a refresh keeps them).
        const mon = d?.pokemon?.name || '';
        if (mon && pageMemory.get('mon') !== mon) {
          pageMemory.set('game', '');
          pageMemory.set('form', '');
          pageMemory.set('mon', mon);
        }
        setDetail(d);
      })
      .catch(() => {
        if (!cancelled) setDetail(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [q]);

  const { recordLastSearch } = useAuth();
  const onSearch = (name: string) => {
    recordLastSearch({ kind: 'pokemon', name });
    navigate('/search?q=' + encodeURIComponent(name));
  };

  return (
    <section className="search-section">
      <h1>Search a Pokémon</h1>
      <SearchBox
        list={list}
        initialValue={q}
        onSearch={onSearch}
        placeholder="Type a Pokémon name…"
      />
      <LastSearchChip
        kind="pokemon"
        visible={!loading && !detail?.pokemon}
      />
      {loading && <p className="empty">Loading…</p>}
      {!loading && !detail && q && (
        <p className="empty">
          No Pokémon found for “{pokemonDisplayName(q)}”. Try another name.
        </p>
      )}
      {detail?.pokemon && (
        <PokemonDetail key={detail.pokemon.name} detail={detail} wantGame={wantGame} />
      )}
    </section>
  );
}

// ---- the Pokémon detail card ----------------------------------------------

interface Form {
  name: string;
  label: string;
  display_name?: string;
  icon?: string;
  icon_alt?: string;
  current?: boolean;
  sprite?: string;
  shiny_sprite?: string;
  female_sprite?: string;
  shiny_female_sprite?: string;
  sprites_by_gen?: Record<string, string>;
  shiny_sprites_by_gen?: Record<string, string>;
  female_sprites_by_gen?: Record<string, string>;
  shiny_female_sprites_by_gen?: Record<string, string>;
  types?: string[];
  types_history?: { gen: number; types: string[] }[];
  stats?: Stat[];
  abilities?: {
    name: string; is_hidden?: boolean; effect?: string; tera?: boolean;
  }[];
  games?: [string, string][];
}

export function PokemonDetail({
  detail,
  wantGame,
}: {
  detail: PokemonDetail;
  wantGame?: string;
}) {
  const p = detail.pokemon!;
  const forms: Form[] = p.forms || [];
  // Alcremie's many forms are all listed in the evolution tree, so its
  // separate Forms picker is hidden.
  const showFormPicker = forms.length > 0 && !/^alcremie(-|$)/.test(p.name);
  const [formIdx, setFormIdx] = useState(-1);
  const [gen, setGen] = useState('');
  const [shinyOn, setShinyOn] = useState(
    () =>
      new URLSearchParams(window.location.search).get('shiny') === '1' ||
      localStorage.getItem('pks-shiny') === '1',
  );
  const [femaleOn, setFemaleOn] = useState(
    () => localStorage.getItem('pks-female') === '1',
  );
  const [tab, setTab] = useState<'details' | 'gameinfo'>(
    () => (pageMemory.get('tab') === 'gameinfo' ? 'gameinfo' : 'details'),
  );
  const [gameInfo, setGameInfo] = useState<GameInfo | null>(null);
  const [giLoading, setGiLoading] = useState(false);
  const [, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  // Links elsewhere on the page (e.g. evolution "Special" methods) point to
  // #tab-gameinfo; switch to that tab and scroll to it.
  useEffect(() => {
    if (location.hash !== '#tab-gameinfo') return;
    setTab('gameinfo');
    requestAnimationFrame(() =>
      document
        .getElementById('tab-gameinfo')
        ?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
    );
  }, [location.key, location.hash]);

  const activeForm: Form | null =
    formIdx >= 0 && forms[formIdx] ? forms[formIdx] : null;

  // The active form's sprite / fact data (the base Pokémon when no form).
  const data = {
    spritesByGen: (activeForm?.sprites_by_gen ?? p.sprites_by_gen) || {},
    shinyByGen: (activeForm?.shiny_sprites_by_gen ?? p.shiny_sprites_by_gen) || {},
    femaleByGen: (activeForm?.female_sprites_by_gen ?? p.female_sprites_by_gen) || {},
    shinyFemaleByGen:
      (activeForm?.shiny_female_sprites_by_gen ??
        p.shiny_female_sprites_by_gen) || {},
    femaleDefault: activeForm?.female_sprite ?? p.female_sprite ?? '',
    shinyFemaleDefault:
      activeForm?.shiny_female_sprite ?? p.shiny_female_sprite ?? '',
    defaultSprite: activeForm?.sprite ?? p.sprite ?? '',
    shinyDefault: activeForm?.shiny_sprite ?? p.shiny_sprite ?? '',
    types: activeForm?.types ?? p.types ?? [],
    typesHistory: (activeForm?.types_history ?? p.types_history) || [],
    stats: activeForm?.stats ?? p.stats ?? [],
    statsHistory: p.stats_history || [],
    abilities: activeForm?.abilities ?? p.abilities ?? [],
    abilitiesHistory: p.abilities_history || [],
    games: (activeForm?.games ?? p.games) || [],
  };

  const formName = activeForm?.name ?? p.name;
  // The title comes from the form's slug in the site's display naming
  // ("Tatsugiri (Curly)", "Gmax Butterfree", "Zygarde (10%)"); a base form's
  // slug is just the species name.
  const displayName = pokemonDisplayName(formName);

  // The Let's Go partner Pikachu / Eevee cannot evolve: while one is on screen
  // the normal line is drawn with the partner as the current node and every
  // evolution greyed out.
  const evoTree: EvoTree | null =
    (formName === 'pikachu-starter' || formName === 'eevee-starter') && activeForm
      ? p.evolution_tree
        ? partnerEvolutionTree(p.evolution_tree as EvoTree, {
            form: formName,
            sprite: activeForm.icon,
            sprite_alt: activeForm.icon_alt,
          }, p.species)
        : {
          slug: formName, q: formName, form: formName, name: displayName,
          sprite: activeForm.icon, sprite_alt: activeForm.icon_alt,
          gen: 7, current: true, no_evolve: true,
          games: ['lets-go-pikachu-lets-go-eevee'], branches: [],
        }
      : (p.evolution_tree as EvoTree | null | undefined) ?? null;

  // Section heading: Forms / Evolution / Forms/Evolution (see sectionTitle).
  const evoTitle = sectionTitle(evoTree, showFormPicker, !!p.form_tree);

  // ---- game selection ----
  const games = data.games;
  useEffect(() => {
    if (!games.length) return;
    if (wantGame && games.some(([g]) => g === wantGame)) {
      setGen(wantGame);
      return;
    }
    // Default to the most recent game this Pokémon is in (newest first), even
    // if it has no sprite for that game — a missing sprite just shows the
    // placeholder, it shouldn't push the default back to an older game.
    for (const g of GAME_ORDER) {
      if (games.some(([k]) => k === g)) {
        setGen(g);
        return;
      }
    }
    setGen(games[0][0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.name]);

  // Remember the game / form / tab in the URL hash so a refresh restores them.
  useEffect(() => {
    if (gen) pageMemory.set('game', gen);
  }, [gen]);
  useEffect(() => {
    pageMemory.set('form', formIdx >= 0 && !forms[formIdx]?.current ? forms[formIdx].name : '');
  }, [formIdx, forms]);
  useEffect(() => {
    pageMemory.set('tab', tab === 'gameinfo' ? 'gameinfo' : '');
  }, [tab]);

  // On a fresh load / refresh, restore the form the page was on before (it
  // was written to the URL hash above). Runs once, on mount.
  useEffect(() => {
    const saved = pageMemory.get('form');
    if (!saved) return;
    const idx = forms.findIndex((f) => f.name === saved && !f.current);
    if (idx >= 0) setFormIdx(idx);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);


  // ---- sprite resolution (game + shiny + female) ----
  const hasFemale =
    Object.keys(data.femaleByGen).length > 0 ||
    !!data.femaleDefault ||
    Object.keys(data.shinyFemaleByGen).length > 0 ||
    !!data.shinyFemaleDefault;
  const femaleHere = (() => {
    const perGame =
      Object.keys(data.femaleByGen).length > 0 ||
      Object.keys(data.shinyFemaleByGen).length > 0;
    if (gen && perGame)
      return !!(data.femaleByGen[gen] || data.shinyFemaleByGen[gen]);
    return hasFemale;
  })();
  // Meowstic / Indeedee / Basculegion: Male and Female are separate records,
  // so the button opens the other one instead of swapping the sprite.
  const gf = genderForm(p.name);
  // PokeAPI gender_rate: chance of female in eighths (-1 genderless, 0
  // male-only, 8 female-only). Every Pokémon with a gender gets the button
  // (as on Compare); a single-gender species is locked to its sex.
  const genderRate = p.gender_rate;
  const showGender = !!gf || genderRate !== -1;
  const genderLocked = !gf && (genderRate === 0 || genderRate === 8);
  const femaleSel = gf
    ? gf.female
    : genderRate === 8
      ? true
      : genderRate === 0
        ? false
        : femaleOn;
  const femaleActive = femaleSel;
  const spriteFemale = !gf && femaleSel && femaleHere;

  const spriteMaps = () =>
    spriteFemale
      ? { n: data.femaleByGen, s: data.shinyFemaleByGen, nd: data.femaleDefault, sd: data.shinyFemaleDefault }
      : { n: data.spritesByGen, s: data.shinyByGen, nd: data.defaultSprite, sd: data.shinyDefault };

  const m = spriteMaps();
  const hasGameSprites = Object.keys(m.n).length > 0;
  const hasGameShinies = Object.keys(m.s).length > 0;
  const spriteMissing = !!(gen && hasGameSprites && !m.n[gen]);
  const shinyMissing =
    shinyOn &&
    !((gen && hasGameShinies ? m.s[gen] : '') || m.sd);
  // The shiny sprite wins when shiny is on (falling back to the normal sprite
  // for that game only if it has no shiny of its own); otherwise the normal
  // sprite. Checking the normal one first would let it mask the shiny forever.
  const url =
    (shinyOn &&
      ((gen && hasGameShinies ? m.s[gen] : '') || m.sd)) ||
    (gen && hasGameSprites ? m.n[gen] : '') ||
    (shinyOn ? m.sd : '') ||
    m.nd;
  const spriteRef = useRef<HTMLImageElement | null>(null);
  const titleRef = useRef<HTMLHeadingElement | null>(null);
  // Animated sprites (3D HOME renders, animated official artwork) are decoded
  // by the browser frame-by-frame as they first play, so a large one stutters
  // at a few FPS until the decoder warms up, then runs at full speed. Forcing
  // a full decode up front (img.decode()) pulls every frame into memory
  // before the animation starts, so it plays smoothly from the first frame.
  // (Firefox and Chromium both lazy-decode animated images.)
  useEffect(() => {
    const img = spriteRef.current;
    if (img) {
      // a new sprite: show the name again until it has loaded
      delete img.dataset.loaded;
      if (img.complete && img.naturalWidth) img.dataset.loaded = '1';
    }
    if (img && img.src) {
      const done = () => {
        img.removeEventListener('load', done);
        // decode() is a no-op for still images and rejects if the file is
        // gone; either way we just let the browser play what it has.
        if (typeof img.decode === 'function') img.decode().catch(() => {});
      };
      if (img.complete) done();
      else img.addEventListener('load', done);
    }
  }, [url]);

  // §55: shrink the title's font until the name + dex number fit the box, so
  // long form names ("Gigantamax Urshifu Single Strike") never clip into the
  // edge. Runs before paint (useLayoutEffect) so there is no flash of a
  // clipped name. The floor keeps it readable; the box's padding (CSS) keeps
  // descenders (g/y/p) from being cut by the bottom edge.
  useLayoutEffect(() => {
    const el = titleRef.current;
    if (!el) return;
    const fit = () => {
      const base = parseFloat(getComputedStyle(el).fontSize);
      el.style.fontSize = '';
      let size = base;
      // Step the size down until it fits (or the floor is hit). scrollWidth
      // reports the full content width even when overflow is hidden.
      while (el.scrollWidth > el.clientWidth + 1 && size > 0.6 * base) {
        size -= 1;
        el.style.fontSize = size + 'px';
      }
    };
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
    // The available width also changes when the form / gender toggles in the
    // title row show or hide, so refit when those change too.
  }, [displayName, hasFemale, forms.length]);
  const missing = spriteMissing || shinyMissing;
  const missingText = spriteMissing
    ? 'No sprite for this game'
    : spriteFemale
      ? 'No shiny female sprite for this game'
      : 'No shiny sprite for this game';

  // ---- facts for the selected game (types / stats / abilities with history) ----
  const g = gen;
  const pastEntry = <E extends { gen: number }>(history?: E[]) => {
    if (!g || !history) return null;
    const genNum = GAME_ORDER.indexOf(g) !== -1 ? genNumber(g) : 0;
    if (!genNum) return null;
    let found: E | null = null;
    for (const e of history) {
      if (e.gen >= genNum && (!found || e.gen < found.gen)) found = e;
    }
    return found;
  };
  const genNumber = (key: string) => {
    const map: Record<string, number> = {
      'champions': 9, 'legends-za': 9, 'scarlet-violet': 9,
      'legends-arceus': 8, 'brilliant-diamond-shining-pearl': 8, 'sword-shield': 8,
      'lets-go-pikachu-lets-go-eevee': 7, 'ultra-sun-ultra-moon': 7, 'sun-moon': 7,
      'omega-ruby-alpha-sapphire': 6, 'x-y': 6,
      'black-2-white-2': 5, 'black-white': 5,
      'heartgold-soulsilver': 4, 'platinum': 4, 'diamond-pearl': 4,
      'emerald': 3, 'firered-leafgreen': 3, 'ruby-sapphire': 3,
      'crystal': 2, 'gold-silver': 2,
      'yellow': 1, 'red-blue': 1,
    };
    return map[key] || 0;
  };

  const tPast = pastEntry<{ gen: number; types: string[] }>(data.typesHistory);
  const types = tPast ? tPast.types : data.types;
  const sPast = pastEntry<{ gen: number; stats: Stat[] }>(data.statsHistory);
  let stats = sPast ? sPast.stats : data.stats;
  // Gen 1 has a single Special stat.
  if (genNumber(g) === 1 && stats.length) {
    const special = stats.find((s) => s.name === 'special-attack');
    stats = stats
      .filter((s) => s.name !== 'special-defense')
      .map((s) =>
        s.name === 'special-attack' && special
          ? { name: 'special', label: 'Special', value: special.value }
          : s,
      );
  }
  const statTotal = stats.reduce((sum, s) => sum + (Number(s.value) || 0), 0);

  const abPast = pastEntry<{ gen: number; abilities: Ability[] }>(
    data.abilitiesHistory,
  );
  let abilities = abPast ? abPast.abilities : data.abilities;
  if (genNumber(g) && genNumber(g) < 5) {
    abilities = abilities.filter((a) => !a.is_hidden);
  }

  // ---- abilities for this game (Legends Z-A passives, demo-gift forms, …) ----
  const za = g === 'legends-za' ? zaPassive(formName) : null;
  const demo = demoGiftAbility(formName);
  const noAbilities = noAbilitiesFor(g, formName) && !za && !demo;

  // ---- moves for the active form ----
  const [moveRows, setMoveRows] = useState<MoveRow[]>([]);
  useEffect(() => {
    // Base form: use the moves the API already returned.
    if (!activeForm && p.moves) {
      setMoveRows(p.moves.map((mv) => ({
        name: mv.name,
        vg: mv.version_group,
        level: mv.level_label,
      })));
      return;
    }
    let cancelled = false;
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

  // ---- game info tab ----
  const giSeq = useRef(0);
  const loadGameInfo = () => {
    if (!gen) return;
    setGiLoading(true);
    const seq = ++giSeq.current;
    api
      .gameInfo(formName, gen)
      .then((d) => {
        if (seq === giSeq.current) setGameInfo(d);
      })
      .catch(() => {})
      .finally(() => {
        if (seq === giSeq.current) setGiLoading(false);
      });
  };
  useEffect(() => {
    if (tab === 'gameinfo') loadGameInfo();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, gen, formName]);

  // ---- handlers ----
  const setShiny = (on: boolean) => {
    setShinyOn(on);
    localStorage.setItem('pks-shiny', on ? '1' : '0');
  };
  const setFemale = (on: boolean) => {
    setFemaleOn(on);
    localStorage.setItem('pks-female', on ? '1' : '0');
  };
  const setGame = (vg: string) => {
    setGen(vg);
    // Reflect the chosen game in the address bar (?game=), without adding a
    // history entry for every tab click.
    const sp = new URLSearchParams(window.location.search);
    if (vg) sp.set('game', vg);
    else sp.delete('game');
    setSearchParams(sp, { replace: true });
  };
  const setForm = (idx: number) => {
    setFormIdx(idx);
    // Jump to the newest game this form is in if the current one lacks it.
    const f = forms[idx];
    if (f && f.games && !f.games.some(([k]) => k === gen)) {
      setGen(f.games[0][0]);
    }
  };

  const smooth =
    /\.webp(\?|$)/.test(url) ||
    /\/other\/home\//.test(url) ||
    gen === 'legends-za' ||
    gen === 'champions';

  return (
    <article className="pokemon-card">
      <div className="game-select-row game-fav-row has-shiny">
        <div className="toggle-row">
          <div className="game-shiny-group">
            {games.length > 0 && (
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
                  {games.map(([key, label]) => (
                    <option key={key} value={key}>{label}</option>
                  ))}
                </select>
              </span>
            )}
          </div>
          <SaveToggle
            kind="pokemon"
            game={gen}
            shiny={shinyOn}
            id={p.name}
            name={displayName}
            sprite={url || undefined}
          />
        </div>
      </div>

      <div className="pokemon-top">
        <div
          className={
            'pokemon-head pokemon-head-split' +
            (!showFormPicker || !p.evolution_tree ? ' pokemon-head-solo' : '')
          }
        >
          <div className="pokemon-main">
            <div className="pokemon-sprite-col">
              <div className="pokemon-title-row">
                <h2 className="pokemon-title" ref={titleRef}>
                  <span>{displayName}</span>
                  <span className="dex">#{p.dex_number ?? p.id}</span>
                </h2>
                <div className="title-toggles">
                  <SaveToggle
                    kind="pokemon"
                    game={gen}
                    shiny={shinyOn}
                    id={p.name}
                    name={displayName}
                    sprite={url || undefined}
                  />
                </div>
              </div>
              <img
                ref={spriteRef}
                className="pokemon-sprite sprite-ph"
                src={url}
                alt={cap(p.name)}
                hidden={missing}
                decoding="sync"
                onLoad={markLoaded}
                style={phStyle(displayName, { w: 160, h: 112, font: 15, max: 22 }, smooth ? { imageRendering: 'auto' } : { imageRendering: 'pixelated' })}
              />
              {missing && (
                <div className="no-shiny-sprite">{missingText}</div>
              )}
              <div className="types-col">
                <div className="types-row">
                  {showGender && (
                    <button
                      type="button"
                      className="game-btn form-btn gender-btn"
                      title={
                        genderLocked
                          ? (femaleActive ? 'Female only' : 'Male only')
                          : femaleActive ? 'Female — click for male' : 'Male — click for female'
                      }
                      aria-pressed={femaleActive}
                      disabled={genderLocked}
                      onClick={() =>
                        gf
                          ? navigate(
                              '/search?q=' + encodeURIComponent(gf.other) +
                                (gen ? '&game=' + encodeURIComponent(gen) : ''),
                            )
                          : setFemale(!femaleOn)
                      }
                    >
                      <span className={femaleActive ? 'gender-female' : 'gender-male'}>
                        {femaleActive ? '♀' : '♂'}
                      </span>
                    </button>
                  )}
                  <div className="types">
                    {types.map((t, i) => (
                      <TypeBadge key={i} type={t} />
                    ))}
                  </div>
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
                </div>
              </div>
            </div>
            <section className="cmp-section pokemon-stats">
              <h3>
                Stats{' '}
                <span className="stat-total">
                  (Total: <span>{statTotal}</span>)
                </span>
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

            <div className="pokemon-side">
              {showFormPicker && (
                <FormToggle
                  label="Forms"
                  // up to 9 forms per row, rows balanced
                  columns={Math.ceil(forms.length / Math.ceil(forms.length / 9))}
                  active={
                    formIdx >= 0
                      ? String(formIdx)
                      : String(forms.findIndex((f) => f.current))
                  }
                  options={forms.map((f, i) => ({
                    key: String(i),
                    label: (
                      <span className="form-btn-inner">
                        {f.icon ? (() => {
                          const sp = shinySprite(f.icon, f.icon_alt, shinyOn);
                          return (
                            <img
                              key={shinyOn ? 's' : 'n'}
                              className="form-sprite"
                              src={sp.src}
                              alt=""
                              loading="lazy"
                              decoding="sync"
                              onError={(e) => spriteChain(e.currentTarget, sp.alts)}
                            />
                          );
                        })() : null}
                        <span className="form-label">{pokemonDisplayName(f.name)}</span>
                      </span>
                    ),
                  }))}
                  onSelect={(k) => setForm(Number(k))}
                />
              )}
              {evoTree && !evoTree.compact && (
                <EvolutionTree
                  tree={evoTree}
                  gen={gen}
                  currentForm={formName}
                  species={p.species}
                  title={evoTitle}
                  shiny={shinyOn}
                />
              )}
              {evoTree?.compact && evoTree && (
                <EvolutionTree
                  tree={evoTree}
                  gen={gen}
                  currentForm={formName}
                  species={p.species}
                  title={evoTitle}
                  shiny={shinyOn}
                />
              )}
            </div>
          </div>
          <section className="cmp-section pokemon-typechart">
            <h3>Type chart</h3>
            <p className="tc-caption">Damage taken from each attacking type.</p>
            <TypeChart types={types} chart={detail.type_chart || {}} />
          </section>
        </div>
      </div>

      <div className="sub-tabs pokemon-tabs" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'details'}
          className={'sub-tab' + (tab === 'details' ? ' active' : '')}
          onClick={() => setTab('details')}
        >
          Details
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'gameinfo'}
          className={'sub-tab' + (tab === 'gameinfo' ? ' active' : '')}
          onClick={() => setTab('gameinfo')}
        >
          Game Info
        </button>
      </div>

      {tab === 'details' && (
        <div id="tab-details" role="tabpanel">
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
            {demo && (
              <div className="ability-list">
                <div className="ability-row passive">
                  <span className="ability-name">
                    {demo.name}
                    {demo.note && (
                      <span className="ability-note">{demo.note}</span>
                    )}
                  </span>
                  <span className="ability-effect">{demo.effect}</span>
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
                      {a.is_hidden && <span className="hidden-tag">Hidden</span>}
                      {a.tera && <span className="tera-tag">Tera</span>}
                    </span>
                    <span className="ability-effect">{a.effect}</span>
                  </Link>
                ))}
              </div>
            )}
          </section>
          <MovesTable
            rows={moveRows}
            gen={gen}
          />
        </div>
      )}

      {tab === 'gameinfo' && (
        <div id="tab-gameinfo" role="tabpanel">
          {giLoading && <p className="empty">Loading game info…</p>}
          {!giLoading && !gameInfo?.info && (
            <p className="empty">
              {gen
                ? 'No game info found for this Pokémon in this game.'
                : 'Pick a game above to see its info.'}
            </p>
          )}
          {gameInfo?.info && (
            <GameInfoBody
              info={gameInfo.info}
              noEvolve={
                !!p.evolution_tree &&
                noEvoLine(p.evolution_tree as EvoTree)?.form === formName
              }
            />
          )}
        </div>
      )}
    </article>
  );
}

// The gender-ratio fact, shown as blue/pink symbols instead of the words
// ("50% male / 50% female" -> ♂ 50% / ♀ 50%). Falls back to the raw text for
// anything it can't parse (e.g. "Genderless").
function genderRatio(value: string) {
  const m = /^([\d.]+)% male \/ ([\d.]+)% female$/.exec(value);
  if (!m) return value;
  return (
    <span className="gender-ratio">
      <span className="gender-male" title="Male">♂</span>
      {m[1]}%
      <span className="sep">/</span>
      <span className="gender-female" title="Female">♀</span>
      {m[2]}%
    </span>
  );
}

// The Game Info tab body (evolution methods, wild locations, Pokédex, data).
function GameInfoBody({
  info,
  noEvolve = false,
}: {
  info: NonNullable<GameInfo['info']>;
  noEvolve?: boolean;
}) {
  // The natures that let this form happen (Toxtricity). A plain const so the
  // `?.length > 0` guard below narrows the optional cleanly (a `?.` in the
  // JSX condition alone leaves the `.map` "possibly undefined").
  const natures = info.evolution_natures;
  return (
    <div className="game-info">
      <p className="gi-heading">
        <b>{info.name}</b> in <b>{info.label}</b>{' '}
        <span className="gi-gen">Generation {info.generation}</span>
      </p>
      {info.not_yet && (
        <p className="gi-note">
          {info.name} was introduced after this game came out, so it is not in{' '}
          {info.label}.
        </p>
      )}

      {noEvolve && info.game !== 'champions' && (
        <section className="cmp-section gi-section">
          <h3>Evolution methods</h3>
          <p className="empty">{info.name} does not evolve.</p>
        </section>
      )}

      {!noEvolve && !!info.evolution?.special_edges?.length && info.game !== 'champions' && (
        <section className="cmp-section gi-section">
          <h3>Evolution methods</h3>
          <ul className="gi-list gi-evo">
            {info.evolution.special_edges.map((e, i) => (
              <li
                key={i}
                className={
                  (e.current ? 'gi-current ' : '') +
                  (!e.available ? 'gi-unavailable' : '')
                }
              >
                <span className="gi-evo-names">
                  {e.src} → {e.dst}
                </span>
                <span className="gi-evo-method" style={{ whiteSpace: 'pre-line' }}>
                  {e.method}
                  {!e.available && <em> (not in {info.label})</em>}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {natures && natures.length > 0 && (
        <section className="cmp-section gi-section">
          <h3>Natures needed to evolve</h3>
          <p className="gi-dex">
            {info.name} becomes this form at level 30 when its nature keeps
            one stat at least as high as the other:
          </p>
          <ul className="gi-list">
            {natures.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </section>
      )}

      <section className="cmp-section gi-section">
        <h3>Where to find it</h3>
        {info.game === 'champions' ? (
          <p className="empty">
            There are no wild encounters in {info.label}. {info.name} can be
            found in Roster Ranch or brought in from Pokémon HOME.
          </p>
        ) : info.encounters?.rows?.length ? (
          <>
            <div className="gi-table-wrap">
              <table className="gi-table">
                <thead>
                  <tr>
                    <th>Location</th>
                    <th>Method</th>
                    <th>Level</th>
                    <th>Chance</th>
                    <th>Versions</th>
                  </tr>
                </thead>
                <tbody>
                  {info.encounters.rows.map((r, i) => (
                    <tr key={i}>
                      <td>{r.location || '—'}</td>
                      <td>{r.method || '—'}</td>
                      <td>{r.levels && r.levels !== '0' ? r.levels : '—'}</td>
                      <td>{r.chance ? r.chance + '%' : '—'}</td>
                      {/* "" means it is a normal encounter in every version of
                          the game, so show "all". */}
                      <td>{r.versions || 'All'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {info.encounters.more > 0 && (
              <p className="gi-note">
                …and {info.encounters.more} more locations.
              </p>
            )}
          </>
        ) : info.encounters?.notes?.length ? (
          <ul className="gi-list">
            {info.encounters.notes.map((n, i) => (
              <li key={i}>
                <span className="gi-evo-names">{n.region}</span>{' '}
                <span>
                  {n.text}
                  {n.version ? ` (${n.version} only)` : ''}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="empty">
            {info.not_yet
              ? `Not available in ${info.label}.`
              : transferNote(info.game, (info.species || info.name).toLowerCase())}
          </p>
        )}
      </section>

      {!!(info.dex?.length || info.entries?.length) && (
        <section className="cmp-section gi-section">
          <h3>Pokédex</h3>
          {info.dex && (
            <p className="gi-dex">
              {info.dex.map((d, i) => (
                <span key={i}>
                  {d.name} <b>#{d.number}</b>
                </span>
              ))}
            </p>
          )}
          {info.entries?.map((e, i) => (
            <blockquote className="gi-entry" key={i}>
              {e.text}
              <cite>{e.version}</cite>
            </blockquote>
          ))}
        </section>
      )}

      {info.facts?.length ? (
        <section className="cmp-section">
          <h3>{info.no_breeding ? 'Pokédex info' : 'Pokédex and Breeding data'}</h3>
          <ul className="stats pd-facts">
            {[...info.facts, ...(info.breeding || [])].map(([label, value], i) => (
              <li key={i}>
                <span>{label}</span>
                <b>{label === 'Gender ratio' ? genderRatio(value) : value}</b>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
