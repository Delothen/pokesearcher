import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router';
import {
  api, type FilterEntry, type PokemonEntry, type Team, type TeamMember,
} from '../api/client';
import { useAuth } from '../context/AuthContext';
import { cap, homeShinyUrl } from '../lib/shared';
import { gameLabel, GAME_OPTIONS } from '../lib/games';
import { TeamSlotGrid } from '../components/TeamSlotGrid';
import { TeamSearchBar } from '../components/TeamSearchBar';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { teamToShowdown, downloadText, parseShowdown } from '../lib/showdown';
import { copyTextAsync } from '../lib/clipboard';
import '../styles/pages/Teams.css';

// The builder keeps the in-progress team in sessionStorage (see
// TeamBuilderPage's WORK_KEY). An unsaved one is listed here as a draft so
// the user can see their progress was kept.
const WORK_KEY = 'ps-team-work';
type Draft = { name: string; members: TeamMember[] };
function readDraft(owner: string): Draft | null {
  try {
    const raw = sessionStorage.getItem(WORK_KEY);
    const w = raw ? JSON.parse(raw) : null;
    if (
      w && Array.isArray(w.members) && w.members.some((m: TeamMember) => m.name) &&
      typeof w.editId !== 'number' && (w.owner || '') === owner
    ) {
      return { name: w.name || 'My team', members: w.members };
    }
  } catch {
    /* unreadable — no draft */
  }
  return null;
}

function DraftCard({
  draft, onDiscard, sprites, filters, types,
}: {
  draft: Draft;
  onDiscard: () => void;
  sprites: (name: string) => string | undefined;
  filters?: Record<string, FilterEntry>;
  types?: Record<string, string[]>;
}) {
  return (
    <div className="team-card team-card-draft">
      <div className="team-card-head">
        <h3>
          {cap(draft.name)} <span className="team-draft-tag">Draft · not saved yet</span>
        </h3>
        <div className="team-card-actions">
          <Link className="btn btn-ghost btn-sm" to="/team/builder">Continue editing</Link>
          <button type="button" className="btn btn-danger btn-sm" onClick={onDiscard}>
            Discard
          </button>
        </div>
      </div>
      <TeamSlotGrid
        members={draft.members.map((m) => {
          const sprite = m.sprite || (m.name ? sprites(m.name) : undefined);
          return {
            ...m,
            sprite,
            sprite_shiny: m.sprite_shiny || (sprite ? homeShinyUrl(sprite) : undefined),
          };
        })}
        types={types}
        filters={filters}
      />
    </div>
  );
}

export function TeamsPage() {
  const { user, ready } = useAuth();
  const [teams, setTeams] = useState<Team[] | null>(null);
  const [list, setList] = useState<PokemonEntry[]>([]);
  const [listReady, setListReady] = useState(false);
  const [monFilters, setMonFilters] = useState<Record<string, FilterEntry>>({});
  const [busyCode, setBusyCode] = useState('');
  const [shareMenuId, setShareMenuId] = useState<number | null>(null);
  const [busyExport, setBusyExport] = useState('');
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');
  const [draft, setDraft] = useState<Draft | null>(null);
  // search + filters for the list of saved teams
  const [q, setQ] = useState('');
  const [fGame, setFGame] = useState('');
  const [fGimmick, setFGimmick] = useState('');
  const [sort, setSort] = useState('newest');
  // the draft belongs to the account that made it (or the signed-out visitor)
  useEffect(() => {
    if (ready) setDraft(readDraft(user || ''));
  }, [ready, user]);
  const [confirm, setConfirm] = useState<
    { kind: 'discard' } | { kind: 'delete'; id: number } | null
  >(null);
  const discardDraft = () => setConfirm({ kind: 'discard' });
  const runConfirm = async () => {
    const c = confirm;
    setConfirm(null);
    if (!c) return;
    if (c.kind === 'discard') {
      try { sessionStorage.removeItem(WORK_KEY); } catch { /* ignore */ }
      setDraft(null);
    } else {
      const ok = await api.deleteTeam(c.id).then(() => true).catch(() => false);
      if (ok) setTeams((prev) => (prev ? prev.filter((t) => t.id !== c.id) : prev));
    }
  };

  // The Pokémon list gives each saved member a sprite for the little grid.
  const spriteMap = useMemo(() => {
    const m = new Map<string, string | undefined>();
    list.forEach((p) => m.set(p.name, p.sprite));
    return m;
  }, [list]);
  const spriteFor = useCallback((name: string) => spriteMap.get(name), [spriteMap]);

  // Each team's Pokémon types (from the coverage endpoint) for the type badges.
  const [typesByTeam, setTypesByTeam] = useState<Record<number, Record<string, string[]>>>({});
  const [draftTypes, setDraftTypes] = useState<Record<string, string[]>>({});
  useEffect(() => {
    if (!teams) return;
    let cancelled = false;
    teams.forEach((t) => {
      api.teamCoverage(t.members)
        .then((c) => {
          if (!cancelled) setTypesByTeam((prev) => ({ ...prev, [t.id]: c.types }));
        })
        .catch(() => { /* badges just don't show */ });
    });
    return () => { cancelled = true; };
  }, [teams]);
  useEffect(() => {
    if (!draft) return;
    let cancelled = false;
    api.teamCoverage(draft.members)
      .then((c) => { if (!cancelled) setDraftTypes(c.types); })
      .catch(() => { /* badges just don't show */ });
    return () => { cancelled = true; };
  }, [draft]);

  useEffect(() => {
    let cancelled = false;
    api.pokemonList()
      .then((l) => { if (!cancelled) setList(l); })
      .catch(() => { /* grid just loses its icons */ })
      .finally(() => { if (!cancelled) setListReady(true); });
    api.filterData('pokemon')
      .then((g) => { if (!cancelled) setMonFilters(g); })
      .catch(() => { /* without it the slot badges just don't show */ });
    if (user) {
      api.teams()
        .then((t) => { if (!cancelled) setTeams(t); })
        .catch(() => {
          if (!cancelled) setTeams([]);
        });
    }
    return () => { cancelled = true; };
  }, [user]);

  // The saved teams after the search box and filters. "Newest first" keeps the
  // order the server sent; the others reorder it.
  const shown = useMemo(() => {
    if (!teams) return null;
    const needle = q.trim().toLowerCase();
    const kinds = (t: Team) => {
      const k = new Set<string>();
      for (const m of t.members) {
        const nm = m.name || '';
        if (nm.includes('-mega')) k.add('mega');
        else if (nm.includes('-gmax') || nm.includes('-eternamax')) k.add('gmax');
        else if (nm.includes('-tera') || nm.includes('-stellar')) k.add('tera');
      }
      return k;
    };
    let out = teams.filter((t) => {
      if (fGame && t.game !== fGame) return false;
      if (fGimmick && !kinds(t).has(fGimmick)) return false;
      if (needle) {
        const hay = (t.name + ' ' + t.members.map((m) => (m.name || '') + ' ' + (m.nickname || '')).join(' ')).toLowerCase();
        if (!hay.includes(needle.replace(/\s+/g, '-')) && !hay.includes(needle)) return false;
      }
      return true;
    });
    if (sort === 'oldest') out = [...out].reverse();
    else if (sort === 'name') out = [...out].sort((a, b) => a.name.localeCompare(b.name));
    else if (sort === 'name_desc') out = [...out].sort((a, b) => b.name.localeCompare(a.name));
    return out;
  }, [teams, q, fGame, fGimmick, sort]);

  if (!ready) {
    return <section className="search-section"><p className="empty">Loading…</p></section>;
  }

  if (!user) {
    return (
      <section className="search-section">
        <div className="team-builder-head">
          <h1>My Teams</h1>
          <Link className="btn" to="/team/builder?new=1">+ New team</Link>
        </div>
        {draft && <DraftCard draft={draft} onDiscard={discardDraft} sprites={spriteFor} filters={monFilters} types={draftTypes} />}
      <ConfirmDialog
        open={confirm !== null}
        title={confirm?.kind === 'delete' ? 'Delete this team?' : 'Discard this unsaved team?'}
        message={confirm?.kind === 'delete'
          ? 'This removes the team from your account. This cannot be undone.'
          : 'Your unsaved team will be lost.'}
        confirmLabel={confirm?.kind === 'delete' ? 'Delete' : 'Discard'}
        onConfirm={runConfirm}
        onCancel={() => setConfirm(null)}
      />
        {!draft && (
          <p className="empty">
            You have no teams yet.{' '}
            <Link to="/team/builder?new=1">Build your first one</Link>.
          </p>
        )}
      </section>
    );
  }

  const deleteTeam = (id: number) => setConfirm({ kind: 'delete', id });

  // Same two options as the Team Builder's share menu: post the team to the
  // Community Teams tab, or copy a link to it.
  const shareTeam = async (team: Team, community: boolean) => {
    setShareMenuId(null);
    setBusyCode(team.name);
    setMsg('');
    setError('');
    try {
      const sharing = api.shareTeam(team.id, { game: team.game, community });
      if (community) {
        await sharing;
      } else {
        // started right now, inside the click, so the browser allows the copy
        const copied = await copyTextAsync(
          sharing.then((sh) => location.origin + '/team/shared/' + sh.code),
        );
        if (!copied) setError('Could not copy the link to your clipboard.');
      }
    } catch {
      setError(
        community
          ? 'Could not post the team.'
          : 'Could not create the share link.',
      );
    } finally {
      setBusyCode('');
    }
  };

  // Download a saved team as a Pokémon Showdown team file.
  const exportShowdown = async (team: Team) => {
    setBusyExport(team.name);
    setMsg('');
    setError('');
    try {
      const text = await teamToShowdown(team.members, { name: team.name, game: team.game });
      const slug = (team.name.trim() || 'my-team').toLowerCase().replace(/\s+/g, '-');
      downloadText(slug + '.txt', text);
      setMsg('Showdown team downloaded for “' + team.name + '”.');
    } catch {
      setError('Could not build the Showdown export.');
    } finally {
      setBusyExport('');
    }
  };

  // Import a team from a Showdown .txt file.
  const fileRef = useRef<HTMLInputElement>(null);
  const importShowdown = async (file: File) => {
    setMsg('');
    setError('');
    try {
      const text = await file.text();
      const valid = new Set(list.map((p) => p.name));
      const { members, skipped, game, name: headerName } = parseShowdown(text, valid);
      if (!members.length) {
        setError('No Pokémon could be read from that file.');
        return;
      }
      const base = file.name.replace(/\.txt$/i, '').replace(/[-_]+/g, ' ').trim();
      const created = await api.createTeam({
        name: headerName || base || 'Imported team',
        members,
        ...(game ? { game } : {}),
      });
      setTeams((prev) => [created, ...(prev || [])]);
      setMsg(
        'Imported “' + created.name + '” (' + members.length + ' Pokémon)' +
          (skipped.length ? '. Skipped: ' + skipped.join(', ') : '.'),
      );
    } catch {
      setError('Could not import that team file.');
    }
  };

  // Attach a sprite to each member so the little grids can show one.
  const withSprites = (t: Team): Team => ({
    ...t,
    members: t.members.map((m) => {
      const sprite = m.sprite || (m.name ? spriteFor(m.name) : undefined);
      return {
        ...m,
        sprite,
        // A shiny member shows the shiny 3D HOME render, not the normal one.
        sprite_shiny: m.sprite_shiny || (sprite ? homeShinyUrl(sprite) : undefined),
      };
    }),
  });

  return (
    <section className="search-section teams-page">
      <div className="team-builder-head">
        <h1>My Teams</h1>
      </div>

      <div className="my-teams-search-row">
        <TeamSearchBar
          value={q}
          onChange={setQ}
          placeholder="Search your teams by name or Pokémon…"
          activeCount={[fGame, fGimmick, sort !== 'newest' ? sort : ''].filter(Boolean).length}
          onClear={() => { setFGame(''); setFGimmick(''); setSort('newest'); }}
          fields={[
            {
              id: 'game', label: 'Game', value: fGame, onChange: setFGame,
              anyLabel: 'All games',
              options: GAME_OPTIONS.map((g) => ({ value: g.key, label: g.label })),
            },
            {
              id: 'gimmick', label: 'Gimmick', value: fGimmick, onChange: setFGimmick,
              anyLabel: 'Any gimmick',
              options: [
                { value: 'mega', label: 'Mega' },
                { value: 'gmax', label: 'G-Max' },
                { value: 'tera', label: 'Tera' },
              ],
            },
            {
              id: 'sort', label: 'Sort by', value: sort, onChange: setSort,
              options: [
                { value: 'newest', label: 'Newest first' },
                { value: 'oldest', label: 'Oldest first' },
                { value: 'name', label: 'Name (A–Z)' },
                { value: 'name_desc', label: 'Name (Z–A)' },
              ],
            },
          ]}
        />
        <div className="team-card-actions my-teams-actions">
          <input
            ref={fileRef}
            type="file"
            accept=".txt,text/plain"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = '';
              if (f) importShowdown(f);
            }}
          />
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => fileRef.current?.click()}
            disabled={!listReady}
          >
            Import
          </button>
          <Link className="btn" to="/team/builder?new=1">+ New team</Link>
        </div>
      </div>

      {error && <p className="team-msg team-msg-err">{error}</p>}
      {msg && <p className="team-msg team-msg-ok">{msg}</p>}

      {draft && <DraftCard draft={draft} onDiscard={discardDraft} sprites={spriteFor} filters={monFilters} types={draftTypes} />}
      <ConfirmDialog
        open={confirm !== null}
        title={confirm?.kind === 'delete' ? 'Delete this team?' : 'Discard this unsaved team?'}
        message={confirm?.kind === 'delete'
          ? 'This removes the team from your account. This cannot be undone.'
          : 'Your unsaved team will be lost.'}
        confirmLabel={confirm?.kind === 'delete' ? 'Delete' : 'Discard'}
        onConfirm={runConfirm}
        onCancel={() => setConfirm(null)}
      />

      {!teams || !listReady ? (
        <p className="empty">Loading…</p>
      ) : teams.length === 0 && draft ? null : teams.length === 0 ? (
        <p className="empty">
          You have no teams yet.{' '}
          <Link to="/team/builder?new=1">Build your first one</Link>.
        </p>
      ) : shown && shown.length === 0 ? (
        <p className="empty">No teams match that search.</p>
      ) : (
        <div className="teams-list">
          {(shown || teams).map((t) => (
            <div className="team-card" key={t.id}>
              <div className="team-card-head">
                <div className="my-team-title">
                  <h3>{cap(t.name)}</h3>
                  <span className="my-team-meta">{t.game ? gameLabel(t.game) : 'All games'}</span>
                </div>
                <div className="team-card-actions">
                  <Link className="btn btn-ghost btn-sm" to={'/team/builder?edit=' + t.id}>
                    Edit
                  </Link>
                  <div className="team-share-wrap">
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() =>
                        setShareMenuId((o) => (o === t.id ? null : t.id))
                      }
                      disabled={busyCode === t.name}
                      aria-haspopup="menu"
                      aria-expanded={shareMenuId === t.id}
                    >
                      {busyCode === t.name ? 'Sharing…' : 'Share'}
                    </button>
                    {shareMenuId === t.id && (
                      <>
                        <div
                          className="share-menu-backdrop"
                          onClick={() => setShareMenuId(null)}
                        />
                        <div className="share-menu" role="menu">
                          <button
                            type="button"
                            role="menuitem"
                            className="share-menu-item"
                            onClick={() => shareTeam(t, true)}
                          >
                            Post to Community Teams
                          </button>
                          <button
                            type="button"
                            role="menuitem"
                            className="share-menu-item"
                            onClick={() => shareTeam(t, false)}
                          >
                            Copy a link to this team
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => exportShowdown(t)}
                    disabled={busyExport === t.name}
                    title="Download a team file for Pokémon Showdown"
                  >
                    {busyExport === t.name ? 'Preparing…' : 'Export'}
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => deleteTeam(t.id)}
                  >
                    Delete
                  </button>
                </div>
              </div>
              <TeamSlotGrid members={withSprites(t).members} types={typesByTeam[t.id]} filters={monFilters} />
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
