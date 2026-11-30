import { copyTextAsync } from '../lib/clipboard';
import {
  useCallback, useEffect, useMemo, useRef, useState,
} from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { api, type FilterEntry, type PokemonEntry, type Team, type TeamMember, type TeamCoverage } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { SearchBox, type SearchBoxHandle } from '../components/SearchBox';
import { TeamSlotGrid } from '../components/TeamSlotGrid';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { MemberEditor } from '../components/MemberEditor';
import { TeamTypeCoverage } from '../components/TeamTypeCoverage';
import { teamToShowdown, downloadText } from '../lib/showdown';
import { ANYTHING_GOES, GAME_OPTIONS } from '../lib/games';
import { homeShinyUrl } from '../lib/shared';
import { slugLabel } from '../lib/slugLabel';
import { encodeTeam, decodeTeam, teamLinkUrl } from '../lib/teamLink';
import { enforceOneGimmick, itemKindsFrom, type ItemKind } from '../lib/gimmicks';
import '../styles/pages/TeamBuilder.css';

// A team's members as exactly six slots (empty slots are {name: ""}).
// The full member (moves, item, ability, shiny, level, IVs, EVs) is kept,
// so an existing team reopens with everything intact.
// The server's content-filter message (bad team name / nickname), if any.
function filterError(e: unknown): string | null {
  const errs = (e as { status?: number; data?: { errors?: Record<string, unknown> } })
    ?.data?.errors;
  const msg = errs?.nickname ?? errs?.name;
  return typeof msg === 'string' ? msg : null;
}

function six(members: TeamMember[]): TeamMember[] {
  const out: TeamMember[] = Array.from({ length: 6 }, () => ({ name: '' }));
  (members || []).slice(0, 6).forEach((m, i) => {
    out[i] = m && m.name
      ? { ...m, sprite: m.sprite }
      : { name: '' };
  });
  return out;
}

export function TeamBuilderPage() {
  const { user, ready } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();

  const [list, setList] = useState<PokemonEntry[]>([]);
  const [items, setItems] = useState<string[]>([]);
  // {item name: [games it exists in]} — loaded to filter the item picker.
  const [itemGames, setItemGames] = useState<Record<string, string[]>>({});
  // Mega Stones / Z-Crystals, for the one-gimmick rule
  const [itemKinds, setItemKinds] = useState<Record<string, ItemKind>>({});
  // The pokemon filter data ({name: {x: gender, f: form kind, ...}}) that
  // drives the slot corner badges (gender / gimmick).
  const [monFilters, setMonFilters] = useState<Record<string, FilterEntry>>({});
  // The selected game ("None" = the empty string): restricts the Pokémon and
  // item pickers to that game, and the editor's moves/abilities/sprite too.
  const [game, setGame] = useState('');
  // "Anything goes" is a rule set, not a real game: the data pickers behave as
  // for "All games" (gameKey ''), but the species lock, the learnset limit and
  // the form-item auto-equip are switched off.
  const anything = game === ANYTHING_GOES;
  const gameKey = anything ? '' : game;
  // True when a team member isn't in the selected game (same rule as the picker).
  const outOfGame = useCallback((n: string) => {
    if (!gameKey) return false;
    const e = list.find((p) => p.name === n);
    return !!e && !(e.games || []).includes(gameKey);
  }, [list, gameKey]);
  const [name, setName] = useState('My team');
  const [members, setMembers] = useState<TeamMember[]>(six([]));
  const [activeSlot, setActiveSlot] = useState<number | null>(null);
  // Set by "Change Pokémon": the next pick from the search bar replaces this
  // slot instead of filling the first empty one.
  const [replaceSlot, setReplaceSlot] = useState<number | null>(null);
  const [editId, setEditId] = useState<number | null>(null);
  // Whether the current team has been saved to an account (drives the Save
  // toggle in the header row).
  const [saved, setSaved] = useState(false);
  // True while the slots / name differ from the last save — that's when the
  // "Save changes" button appears (so editing a saved team is a one-click
  // update, not an unsave→save toggle round-trip).
  const [dirty, setDirty] = useState(false);

  const [coverage, setCoverage] = useState<TeamCoverage | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState('');
  // Small status line above the Save / Remove button. Autosaves set it
  // instead of disabling the button, so the button never flickers.
  const [saveNote, setSaveNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [autoSaving, setAutoSaving] = useState(false);
  useEffect(() => {
    if (!saveNote || !saveNote.ok) return;
    const t = setTimeout(() => setSaveNote(null), 3000);
    return () => clearTimeout(t);
  }, [saveNote]);
  const [error, setError] = useState('');
  // Shown when a logged-out user asks to save: prompts them to log in or
  // register without throwing the in-progress team away.
  const [savePrompt, setSavePrompt] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState(false);
  // In-progress work is kept in sessionStorage so leaving the builder (to
  // Compare, Natures, …) and coming back restores the team exactly as it was.
  // `workReady` flips once the restore has run, so the empty first render never
  // overwrites what was stored.
  const WORK_KEY = 'ps-team-work';
  const [workReady, setWorkReady] = useState(false);

  // A signed-out user can build freely, but saving needs an account. We keep
  // the work in sessionStorage so it survives the log-in round-trip: the
  // builder stashes it before sending them off, and restores it when they
  // come back with no saved team to load.
  const DRAFT_KEY = 'ps-team-draft';
  // What the visitor was trying to do ('save' / 'share'): after they log in
  // or sign up the team is saved to their account for them.
  const pendingAction = useRef<'save' | 'share' | null>(null);
  const stashDraft = () => {
    try {
      sessionStorage.setItem(
        DRAFT_KEY,
        JSON.stringify({ name, members, game, pending: pendingAction.current }),
      );
    } catch {
      /* storage full or unavailable — the draft just won't survive */
    }
  };
  const clearDraft = () => {
    try {
      sessionStorage.removeItem(DRAFT_KEY);
    } catch {
      /* ignore */
    }
  };

  // The Pokémon list drives the picker and gives us a sprite for each pick;
  // the item list drives the per-Pokémon item picker.
  useEffect(() => {
    let cancelled = false;
    api.pokemonList()
      .then((l) => { if (!cancelled) setList(l); })
      .catch(() => { /* the picker will just have no icons */ });
    api.itemList(true)
      .then((l) => { if (!cancelled) setItems(l); })
      .catch(() => { /* the item picker just has no list */ });
    api.itemGames()
      .then((g) => { if (!cancelled) setItemGames(g); })
      .catch(() => { /* without it the item filter is a no-op */ });
    api.filterData('item')
      .then((g) => { if (!cancelled) setItemKinds(itemKindsFrom(g)); })
      .catch(() => { /* without it every item is offered */ });
    api.filterData('pokemon')
      .then((g) => { if (!cancelled) setMonFilters(g); })
      .catch(() => { /* without it the slot badges just don't show */ });
    return () => { cancelled = true; };
  }, []);

  // Open an existing team when the URL says ?edit=<id>.
  useEffect(() => {
    const id = params.get('edit');
    if (!id) return;
    const n = parseInt(id, 10);
    if (!Number.isFinite(n) || n <= 0) return;
    let cancelled = false;
    api.team(n)
      .then((t) => {
        if (cancelled) return;
        setEditId(t.id);
        setName(t.name);
        setGame(t.game || '');
        // A saved member's `sprite` is the 3D HOME render; derive the shiny
        // twin from it so the shiny toggle has a shiny 3D to show.
        const loaded = six(t.members.map((m) => ({
          ...m,
          sprite_shiny: m.sprite_shiny || homeShinyUrl(m.sprite) || undefined,
        })));
        setMembers(loaded);
        setSaved(true); // it came from the account
        lastSaved.current = sig(t.name, loaded, t.game || '');
        setDirty(false);
        // a real team was loaded, so the stashed draft is no longer needed
        clearDraft();
      })
      .catch(() => {
        if (!cancelled) setError('Could not load that team.');
      });
    return () => { cancelled = true; };
  }, [params]);

  // Open a shared team when the URL says ?open=<code>: seed the builder from
  // the shared copy but leave editId null, so saving it creates a brand-new
  // team on the user's account rather than touching the shared one.
  useEffect(() => {
    const code = params.get('open');
    if (!code) return;
    let cancelled = false;
    api.sharedTeam(code)
      .then((s) => {
        if (cancelled) return;
        const loaded = six(s.members.map((m) => ({
          ...m,
          sprite_shiny: m.sprite_shiny || homeShinyUrl(m.sprite) || undefined,
        })));
        setName(s.name);
        setGame(s.game || '');
        setMembers(loaded);
        lastSaved.current = sig(s.name, loaded, s.game || '');
        setDirty(false);
        clearDraft(); // a real team was loaded, the stashed draft is stale
      })
      .catch(() => {
        if (!cancelled) setError('Could not open that shared team.');
      });
    return () => { cancelled = true; };
  }, [params]);

  // ?link=<data>: a team shared by link (the team is inside the link). Seed
  // the builder from it; saving creates a new team on the user's account.
  useEffect(() => {
    const data = params.get('link');
    if (!data) return;
    let cancelled = false;
    Promise.all([decodeTeam(data), api.pokemonList().catch(() => [] as PokemonEntry[])])
      .then(([t, l]) => {
        if (cancelled) return;
        if (!t) { setError('Could not open that shared team.'); return; }
        const loaded = six(t.members.map((m) => {
          const sprite = l.find((p) => p.name === m.name)?.sprite;
          return {
            ...m,
            sprite,
            sprite_shiny: homeShinyUrl(sprite) || undefined,
          };
        }));
        setName(t.name);
        setGame(t.game || '');
        setMembers(loaded);
        lastSaved.current = sig(t.name, loaded, t.game || '');
        setDirty(false);
        clearDraft();
      });
    return () => { cancelled = true; };
  }, [params]);

  // No ?edit= / ?open= in the URL: if the user just came back from logging
  // in (they stashed a draft before going), bring their in-progress team back.
  useEffect(() => {
    // wait for the sign-in check: the stored work belongs to one account
    if (!ready) return;
    // ?new=1 (the "+ New team" button): start blank, dropping any stored work
    if (params.get('new')) {
      try {
        sessionStorage.removeItem(WORK_KEY);
        sessionStorage.removeItem(DRAFT_KEY);
      } catch {
        /* ignore */
      }
      setParams({}, { replace: true });
      setWorkReady(true);
      return;
    }
    if (params.get('edit') || params.get('open') || params.get('link')) {
      setWorkReady(true);
      return;
    }
    let draft: {
      name: string; members: TeamMember[]; game?: string;
      pending?: 'save' | 'share' | null;
    } | null = null;
    try {
      const raw = sessionStorage.getItem(DRAFT_KEY);
      if (raw) draft = JSON.parse(raw);
    } catch {
      draft = null;
    }
    if (draft && draft.members && draft.members.some((m) => m.name)) {
      setName(draft.name);
      setMembers(six(draft.members));
      if (typeof draft.game === 'string') setGame(draft.game);
      clearDraft();
      // They just logged in / signed up to save or share this team: move it
      // onto their account now.
      if (draft.pending && user) {
        const d = draft;
        const nm = d.name;
        const ms = six(d.members);
        api.createTeam({ name: nm, members: ms, game: draft.game || '' })
          .then((t) => {
            setEditId(t.id);
            setSaved(true);
            setParams({ edit: String(t.id) }, { replace: true });
            lastSaved.current = sig(nm, ms, d.game || '');
            setDirty(false);
            setSavedMsg('Team saved to your account.');
            if (d.pending === 'share') setShareMenu(true);
          })
          .catch((e) => setError(filterError(e) ?? 'Could not save the team to your account.'));
      }
    } else {
      // No log-in draft: restore the in-progress team left by an earlier visit
      // to the builder in this browser session (§8.7).
      try {
        const raw = sessionStorage.getItem(WORK_KEY);
        const w = raw ? JSON.parse(raw) : null;
        // only this account's own work (or the signed-out visitor's) comes back
        if (
          w && (w.owner || '') === (user || '') &&
          Array.isArray(w.members) && w.members.some((m: TeamMember) => m.name)
        ) {
          setName(w.name || 'My team');
          setMembers(six(w.members));
          if (typeof w.game === 'string') setGame(w.game);
          if (typeof w.activeSlot === 'number') setActiveSlot(w.activeSlot);
          if (typeof w.editId === 'number') {
            setEditId(w.editId);
            setSaved(!!w.saved);
          }
          lastSaved.current = typeof w.lastSaved === 'string' ? w.lastSaved : '';
        }
      } catch {
        /* unreadable — start fresh */
      }
    }
    setWorkReady(true);
    // runs once, when the sign-in check has finished
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready]);

  // The list carries the 3D HOME render for every Pokémon. When a team is
  // loaded from storage (a saved / shared team, or a stashed draft) its
  // members may have baked in an older 2D sprite, so re-derive each member's
  // sprite + shiny from the list by name to keep the slots on the 3D stills.
  useEffect(() => {
    if (!list.length) return;
    setMembers((prev) => {
      let changed = false;
      const next = prev.map((m) => {
        if (!m.name) return m;
        const entry = list.find((p) => p.name === m.name);
        if (!entry) return m;
        const sprite = entry.sprite || m.sprite;
        const shiny = entry.sprite_3d
          ? homeShinyUrl(entry.sprite) || m.sprite_shiny
          : m.sprite_shiny;
        if (sprite === m.sprite && shiny === m.sprite_shiny) return m;
        changed = true;
        return { ...m, sprite, sprite_shiny: shiny || undefined };
      });
      return changed ? next : prev;
    });
  }, [list]);

  // The server doesn't store sprite URLs, so a team (re)loaded from the
  // account — including right after the Saved toggle is switched on, which
  // saves it and reloads it by id — comes back with no sprite and the slots
  // would show "?". Fill any missing sprite in from the Pokémon list. Only
  // members without one are touched, so nothing else is overwritten.
  useEffect(() => {
    if (!list.length) return;
    if (!members.some((m) => m.name && !m.sprite)) return;
    setMembers((prev) =>
      prev.map((m) => {
        if (!m.name || m.sprite) return m;
        const entry = list.find((p) => p.name === m.name);
        if (!entry || !entry.sprite) return m;
        return {
          ...m,
          sprite: entry.sprite,
          sprite_shiny: m.sprite_shiny
            || (entry.sprite_3d ? homeShinyUrl(entry.sprite) : '') || undefined,
        };
      }),
    );
  }, [list, members]);

  // The single search bar at the top: focusing it (from an empty slot) is
  // how a Pokémon gets added, so no per-slot picker is needed.
  const searchRef = useRef<SearchBoxHandle>(null);

  // Live coverage: recompute a short while after the members settle, so we
  // don't fire a request on every keystroke of the picker.
  const covTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (covTimer.current) clearTimeout(covTimer.current);
    if (!members.some((m) => m.name)) {
      setCoverage(null);
      return;
    }
    covTimer.current = setTimeout(() => {
      api.teamCoverage(members)
        .then(setCoverage)
        .catch(() => { setCoverage(null); });
    }, 350);
    return () => { if (covTimer.current) clearTimeout(covTimer.current); };
  }, [members]);

  const pickFor = useCallback(
    (slot: number) => (chosen: string) => {
      const entry = list.find((p) => p.name === chosen);
      // Typed text that isn't a real Pokémon in this game is ignored.
      if (!entry) return;
      if (gameKey && !(entry.games || []).includes(gameKey)) return;
      // One species per team (every rule set but Anything goes), so Enter
      // can't bypass what the dropdown already hides.
      if (!anything) {
        const sp = entry.species || entry.name;
        const dup = members.some((m, i) => {
          if (!m.name || i === slot) return false;
          const e = list.find((p) => p.name === m.name);
          return (e?.species || m.name) === sp;
        });
        if (dup) return;
      }
      setMembers((prev) => {
        const next = six(prev);
        // A fresh pick starts clean: no moves / item from the old one, but
        // perfect IVs (31) — the default a competitive team is built with.
        next[slot] = {
          name: chosen,
          sprite: entry ? entry.sprite : undefined,
          // The shiny 3D HOME render, so the slot can show a shiny when the
          // member's shiny toggle is on (only for a real 3D HOME render).
          sprite_shiny: entry?.sprite_3d ? homeShinyUrl(entry.sprite) || undefined : undefined,
          ivs: [31, 31, 31, 31, 31, 31],
        };
        return next;
      });
      // A form that needs an item (a Mega form -> its stone, a Primal form ->
      // its orb, an Origin form -> its orb, a fusion -> its Key Item, an
      // Arceus form -> its plate) gets it pre-equipped. The game matters for
      // Arceus's Blank Plate, which only exists in Legends: Arceus.
      if (anything) {
        setActiveSlot(null);
        return;
      }
      api.formItem(chosen, gameKey)
        .then((r) => {
          const item = r.item;
          if (item) {
            setMembers((prev) => {
              const next = six(prev);
              if (next[slot].name !== chosen) return prev; // changed since
              // Item clause: an item can only be on one team member (every
              // rule set but Anything goes), so a taken item is not equipped.
              if (next.some((m, i) => i !== slot && m.item === item)) return prev;
              next[slot] = { ...next[slot], item };
              return next;
            });
          }
        })
        .catch(() => { /* the form just has no item of its own */ });
      setActiveSlot(null);
    },
    [list, gameKey, anything, members],
  );

  // The search bar at the top of the page adds a Pokémon to the first empty
  // slot (clicking a specific slot still opens the picker for that slot).
  const pickFirstEmpty = useCallback((typed: string) => {
    const idx = replaceSlot !== null ? replaceSlot : members.findIndex((m) => !m.name);
    if (idx === -1) return; // all six filled
    // Enter sends hand-typed text: map it to the real Pokémon name.
    const t = typed.trim().toLowerCase();
    const hit = list.find((p) => p.name === t)
      || list.find((p) => slugLabel(p.name, 'pokemon').toLowerCase() === t);
    if (!hit) return;
    pickFor(idx)(hit.name);
    setReplaceSlot(null);
  }, [members, pickFor, list, replaceSlot]);

  // The pickers, cut down to the selected game. "None" (the empty string)
  // shows everything. A Pokémon is in the game when its `games` list says so;
  // an item when its item-games list says so.
  const gameList = useMemo(() => {
    // One species per team: once any form of a species is on the team, the
    // rest of that line (base + Megas + regional forms) is hidden, so you
    // can't put Rayquaza AND Mega Rayquaza. The slot being edited is skipped,
    // so its own species stays visible and it can be swapped for a sibling.
    const used = new Set<string>();
    members.forEach((m, i) => {
      if (!m.name || i === activeSlot) return;
      const e = list.find((p) => p.name === m.name);
      used.add(e?.species || m.name);
    });
    // Anything goes: no one-species rule, so nothing is hidden.
    const pool = anything
      ? list
      : list.filter((p) => !p.species || !used.has(p.species));
    return gameKey ? pool.filter((p) => (p.games || []).includes(gameKey)) : pool;
  }, [list, gameKey, anything, members, activeSlot]);
  const gameItems = useMemo(
    () => (gameKey
      ? items.filter((n) => (itemGames[n] || []).includes(gameKey))
      : items),
    [items, itemGames, gameKey],
  );

  // Item clause: outside "Anything goes" an item can be used only once per
  // team, so the picker hides items another member is already holding.
  const pickerItems = useMemo(() => {
    if (anything) return gameItems;
    const taken = new Set(
      members
        .filter((m, i) => i !== activeSlot && m.item)
        .map((m) => m.item),
    );
    return gameItems.filter((n) => !taken.has(n));
  }, [gameItems, members, activeSlot, anything]);

  // Switching to a rule set with the item clause: later duplicates lose theirs.
  const changeGame = (g: string) => {
    setGame(g);
    if (g === ANYTHING_GOES) return;
    setMembers((prev) => {
      const seen = new Set<string>();
      let changed = false;
      const next = prev.map((raw) => {
        // one gimmick per Pokémon
        const m = enforceOneGimmick(raw, itemKinds);
        if (m !== raw) changed = true;
        if (!m.item) return m;
        if (seen.has(m.item)) { changed = true; return { ...m, item: '' }; }
        seen.add(m.item);
        return m;
      });
      return changed ? next : prev;
    });
  };

  const updateSlot = (slot: number, member: TeamMember) => {
    setMembers((prev) => {
      const next = six(prev);
      // The member changed form (a form item was swapped in the editor): the
      // slot takes that form's sprite too.
      if (member.name && member.name !== next[slot]?.name) {
        const entry = list.find((p) => p.name === member.name);
        if (entry) {
          member = {
            ...member,
            sprite: entry.sprite,
            sprite_shiny: entry.sprite_3d
              ? homeShinyUrl(entry.sprite) || undefined
              : undefined,
          };
        }
      }
      next[slot] = member;
      return next;
    });
  };

  const clearSlot = (slot: number) => {
    setMembers((prev) => {
      const next = six(prev);
      next[slot] = { name: '' };
      return next;
    });
    setActiveSlot(null);
  };

  // Clicking a slot: a filled slot opens its editor; an empty slot focuses
  // the single search bar at the top (which adds to the first empty slot),
  // so there is no second per-slot picker.
  const onSlotClick = (i: number) => {
    if (members[i] && members[i].name) {
      setActiveSlot(i);
    } else {
      // Focus the top search bar and open its suggestion list.
      searchRef.current?.open();
    }
  };

  const filled = members.filter((m) => m.name).length;
  const activeMember = activeSlot !== null ? members[activeSlot] : null;
  const showEditor = activeSlot !== null && Boolean(activeMember?.name);

  // Track "unsaved changes": any edit to the name or a slot marks the team
  // dirty, so a saved team being edited can be updated with one click
  // ("Save changes") instead of an unsave→save toggle round-trip.
  const lastSaved = useRef<string>('');
  // The "meaningful" shape of the team, minus the derived display fields
  // (sprite / sprite_shiny). Those are re-derivable from the name, and the
  // Pokémon-list effect rewrites them on load — so excluding them keeps a
  // freshly-loaded team from being flagged dirty before the user touches it.
  const sig = (nm: string, ms: TeamMember[], g: string = game) =>
    JSON.stringify({
      name: nm,
      game: g,
      members: ms.map(({ sprite, sprite_shiny, ...rest }) => rest),
    });
  useEffect(() => {
    setDirty(
      lastSaved.current !== '' && sig(name, members) !== lastSaved.current,
    );
  }, [name, members, game]);

  // Keep the in-progress team (and which slot / game it is on) so it survives
  // leaving the builder and coming back (§8.7).
  useEffect(() => {
    if (!workReady) return;
    try {
      if (members.some((m) => m.name)) {
        sessionStorage.setItem(
          WORK_KEY,
          JSON.stringify({
            name, members, game, activeSlot, editId, saved,
            owner: user || '',
            lastSaved: lastSaved.current,
          }),
        );
      } else {
        sessionStorage.removeItem(WORK_KEY);
      }
    } catch {
      /* storage full or unavailable — the work just won't survive */
    }
  }, [workReady, name, members, game, activeSlot, editId, saved, user]);

  // Autosave: once a team is saved to the account, edits (including anything
  // in the member editor) are written back shortly after the last change.
  // A failed attempt is not retried until the team changes again.
  const autoFailed = useRef('');
  useEffect(() => {
    if (!saved || !editId || !user || !dirty || saving || autoSaving || filled === 0) return;
    if (autoFailed.current === sig(name, members, game)) return;
    const t = setTimeout(() => { save(true); }, 800);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [saved, editId, user, dirty, saving, autoSaving, name, members, game]);

  // The Save toggle's off-side: drop the team from the account (delete it) and
  // remove it from the Saved list, then return the builder to a fresh,
  // unsaved team. The current slots are kept so nothing the user typed is lost.
  const unsave = async () => {
    if (!user || !editId) return;
    setSaving(true);
    setError('');
    setSavedMsg('');
    try {
      await api.deleteTeam(editId);
      setSaved(false);
      setEditId(null);
      setParams({ edit: '' }, { replace: true });
      setSavedMsg('Team removed from your account.');
    } catch (e) {
      autoFailed.current = sig(name, members, game);
      setError(
        e instanceof Error && /401/.test(e.message)
          ? 'Log in to manage your teams.'
          : 'Could not remove the team.',
      );
    } finally {
      setSaving(false);
    }
  };

  const save = async (silent = false) => {
    if (filled === 0) return;
    // The builder itself needs no account, but saving to the site does. For a
    // logged-out user we keep their work (stashed in sessionStorage) and show
    // an inline prompt to log in or register, so the team isn't thrown away.
    if (!user) {
      pendingAction.current = 'save';
      stashDraft();
      setSavePrompt(true);
      return;
    }
    setSavePrompt(false);
    // a silent autosave must not disable the button (it would flicker)
    if (silent) setAutoSaving(true); else setSaving(true);
    // a silent autosave leaves the message area alone, so a failed one does
    // not blink the "Save changes" button away on every retry
    if (!silent) {
      setError('');
      setSavedMsg('');
    }
    try {
      let t;
      if (editId) {
        t = await api.updateTeam(editId, { name, members, game });
        setEditId(t.id);
        setSaved(true);
        if (!silent) setSavedMsg('Team updated.');
      } else {
        t = await api.createTeam({ name, members, game });
        setEditId(t.id);
        setSaved(true);
        setParams({ edit: String(t.id) }, { replace: true });
        setSavedMsg('Team saved.');
      }
      // The team now matches what's on the account — not dirty.
      lastSaved.current = sig(name, members, game);
      setDirty(false);
      setError('');
      setSaveNote({ ok: true, text: 'Changes saved' });
      // the team is now saved, so the stashed draft is no longer needed
      clearDraft();
    } catch (e) {
      // no automatic retry until the team changes again
      autoFailed.current = sig(name, members, game);
      setSaveNote({ ok: false, text: 'Changes were not saved' });
      setError(
        filterError(e) ??
          (e instanceof Error && /401/.test(e.message)
            ? 'Log in to save your team.'
            : 'Could not save the team.'),
      );
    } finally {
      if (silent) setAutoSaving(false); else setSaving(false);
    }
  };

  // Export the current roster as a Pokémon Showdown team file. No login and
  // no save needed — it works on whatever is in the slots right now, so a
  // visitor can test a team on Showdown before ever creating an account.
  const [exporting, setExporting] = useState(false);
  const exportShowdown = async () => {
    if (filled === 0) return;
    setExporting(true);
    setError('');
    try {
      const text = await teamToShowdown(members);
      const slug = (name.trim() || 'my-team').toLowerCase().replace(/\s+/g, '-');
      downloadText(slug + '.txt', text);
      setSavedMsg('Showdown team downloaded — paste it into Showdown’s team importer.');
    } catch {
      setError('Could not build the Showdown export.');
    } finally {
      setExporting(false);
    }
  };

  // The "Share team" menu offers two things: (1) post the team to the
  // Community Teams tab, (2) copy a one-off link to the exact team. Both work
  // on the in-progress team (no save needed); for a saved team the link
  // re-uses the saved copy.
  const [shareMenu, setShareMenu] = useState(false);
  const shareToCommunity = async () => {
    // Sharing (posting to Community Teams) needs an account, like saving.
    if (!user) {
      pendingAction.current = 'share';
      stashDraft();
      setShareMenu(false);
      setSavePrompt(true);
      return;
    }
    setSaving(true);
    setError('');
    setSavedMsg('');
    try {
      const shared = editId
        ? await api.shareTeam(editId, { game, community: true })
        : await api.shareTeamFromBuilder({ name, members, game, community: true });
      setSavedMsg('Posted “' + shared.name + '” to the Community Teams tab.');
      setShareMenu(false);
    } catch (e) {
      setError(
        filterError(e) ??
          (e instanceof Error && /401/.test(e.message)
            ? 'Log in to share your team.'
            : 'Could not post the team.'),
      );
    } finally {
      setSaving(false);
    }
  };
  const copyShareLink = async () => {
    // A plain share link needs no account (only posting to Community does).
    setSaving(true);
    setError('');
    setSavedMsg('');
    try {
      // The link holds the team itself: nothing is stored on the server.
      const copied = await copyTextAsync(
        encodeTeam({ name, game, members }).then(teamLinkUrl),
      );
      if (!copied) setError('Could not copy the link to your clipboard.');
      setShareMenu(false);
    } catch {
      setError('Could not create the share link.');
    } finally {
      setSaving(false);
    }
  };

  if (!ready) {
    return <section className="search-section"><p className="empty">Loading…</p></section>;
  }

  return (
    <section className="search-section team-builder">
      <div className="team-builder-head">
        <h1>Team Builder</h1>
        <Link className="btn btn-ghost" to="/teams">
          ← All my teams
        </Link>
      </div>

      <div className="team-builder-layout">
        <div className="team-builder-main">
          <div className="team-name-row">
            <input
              className="team-name-input"
              type="text"
              value={name}
              maxLength={64}
              onChange={(e) => setName(e.target.value)}
              placeholder="My team"
              aria-label="Team name"
            />
            <select
              className="team-game-select"
              value={game}
              onChange={(e) => changeGame(e.target.value)}
              aria-label="Game"
            >
              <option value={ANYTHING_GOES}>Anything goes</option>
              <option value="">All games</option>
              {GAME_OPTIONS.filter((g) => g.key !== ANYTHING_GOES).map((g) => (
                <option key={g.key} value={g.key}>{g.label}</option>
              ))}
            </select>
            <div className="team-save-wrap">
              {saveNote && (
                <span
                  className={'team-save-note ' + (saveNote.ok ? 'ok' : 'err')}
                  role="status"
                >
                  {saveNote.text}
                </span>
              )}
              <button
                type="button"
                className={'btn btn-ghost team-save-btn' + (user && saved ? ' is-saved' : '')}
                disabled={saving || filled === 0}
                onClick={() => { if (user && saved) setConfirmRemove(true); else save(); }}
                title={user && saved
                  ? 'Remove this team from your account'
                  : user
                    ? 'Save this team to your account'
                    : 'Saves to your account — you will be asked to log in'}
              >
                {user && saved ? 'Remove team' : 'Save team'}
              </button>
            </div>
            {saved && dirty && Boolean(error) && (
              <button
                type="button"
                className="btn team-save-changes-btn"
                onClick={() => save()}
                disabled={saving}
                title="Save your changes to this team"
              >
                {saving ? 'Saving…' : 'Save changes'}
              </button>
            )}
            <button
              type="button"
              className="btn btn-ghost team-export-btn"
              onClick={exportShowdown}
              disabled={exporting || filled === 0}
              title="Download a team file for Pokémon Showdown"
            >
              {exporting ? 'Preparing…' : 'Export team file'}
            </button>
            {(
              <div className="team-share-wrap">
                <button
                  type="button"
                  className="btn btn-ghost team-share-btn"
                  onClick={() => setShareMenu((o) => !o)}
                  disabled={saving || filled === 0}
                  aria-haspopup="menu"
                  aria-expanded={shareMenu}
                >
                  <svg
                    className="team-share-icon"
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <circle cx="18" cy="5" r="3" />
                    <circle cx="6" cy="12" r="3" />
                    <circle cx="18" cy="19" r="3" />
                    <line x1="8.6" y1="10.5" x2="15.4" y2="6.5" />
                    <line x1="8.6" y1="13.5" x2="15.4" y2="17.5" />
                  </svg>
                  Share team
                </button>
                {shareMenu && (
                  <>
                    <div
                      className="share-menu-backdrop"
                      onClick={() => setShareMenu(false)}
                    />
                    <div className="share-menu" role="menu">
                      <button
                        type="button"
                        role="menuitem"
                        className="share-menu-item"
                        onClick={shareToCommunity}
                      >
                        Post to Community Teams
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="share-menu-item"
                        onClick={copyShareLink}
                      >
                        Copy a link to this team
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>

          {/* The Pokémon search bar sits under the team name / game / save /
              export / share row (and above the slots): focusing it is how a
              Pokémon gets added to the first empty slot. */}
          <SearchBox
            ref={searchRef}
            list={gameList}
            placeholder={game
              ? 'Search Pokémon in ' + (GAME_OPTIONS.find((g) => g.key === game)?.label || '') + '…'
              : 'Search for a Pokémon to add…'}
            onSearch={pickFirstEmpty}
            clearAfterPick
          />

          <TeamSlotGrid
            members={members}
            types={coverage?.types}
            filters={monFilters}
            activeIndex={activeSlot ?? undefined}
            onSlotClick={onSlotClick}
            onClear={clearSlot}
            unavailable={outOfGame}
          />

          {showEditor && activeMember && (
            <MemberEditor
              key={activeSlot + ':' + activeMember.name}
              member={activeMember}
              items={pickerItems}
              game={gameKey}
              anythingGoes={anything}
              itemKinds={itemKinds}
              onChange={(m) => updateSlot(activeSlot!, m)}
              onChangePokemon={() => {
                setReplaceSlot(activeSlot);
                searchRef.current?.open();
              }}
              onClear={() => clearSlot(activeSlot!)}
              onPromptSave={() => {
                pendingAction.current = 'save';
                stashDraft();
                setSavePrompt(true);
              }}
            />
          )}

          {/* Team type coverage, full width under the slots and editor. The
              chart maps each attacking type to the team's best multiplier
              (a single "team" entry), rendered the way the Pokemon page does. */}
          <aside className="team-builder-coverage">
            <h2>Team type coverage</h2>
            <TeamTypeCoverage coverage={coverage} members={members} />
          </aside>

          {error && <p className="team-msg team-msg-err">{error}</p>}

          <ConfirmDialog
            open={confirmRemove}
            title="Remove this team?"
            message="This removes the team from your account. Your current slots stay in the builder."
            confirmLabel="Remove team"
            busy={saving}
            onConfirm={async () => { await unsave(); setConfirmRemove(false); }}
            onCancel={() => setConfirmRemove(false)}
          />

          {savePrompt && !user && (
            <div className="team-save-prompt">
              <p>
                Saving or sharing a team needs an account. Log in — or create
                one — and this team will be saved to it.
              </p>
              <div className="team-save-prompt-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    stashDraft();
                    setSavePrompt(false);
                    navigate('/login?returnTo=/team/builder');
                  }}
                >
                  Log in
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => {
                    stashDraft();
                    setSavePrompt(false);
                    navigate('/register?returnTo=/team/builder');
                  }}
                >
                  Create account
                </button>
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => setSavePrompt(false)}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
