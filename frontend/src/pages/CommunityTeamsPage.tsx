import {
  useCallback, useEffect, useMemo, useRef, useState,
} from 'react';
import { Link, useNavigate } from 'react-router';
import {
  api, type CommunityTeam, type FilterEntry, type PokemonEntry, type TeamMember,
} from '../api/client';
import { useAuth } from '../context/AuthContext';
import { cap, homeShinyUrl } from '../lib/shared';
import { teamToShowdown, downloadText } from '../lib/showdown';
import { GAME_OPTIONS } from '../lib/games';
import { TeamSlotGrid } from '../components/TeamSlotGrid';
import { UserAvatar, UserOverlay } from '../components/UserOverlay';
import '../styles/pages/CommunityTeams.css';

// The battle gimmicks a card can be filtered by (the slot's corner badge).
const GIMMICKS = [
  { key: 'mega', label: 'Mega' },
  { key: 'gmax', label: 'G-Max' },
  { key: 'tera', label: 'Tera' },
];

const SORTS = [
  { key: 'newest', label: 'Newest first' },
  { key: 'oldest', label: 'Oldest first' },
  { key: 'rating', label: 'Top rated' },
  { key: 'lowest', label: 'Lowest rated' },
  { key: 'most_reviews', label: 'Most reviewed' },
  { key: 'least_reviews', label: 'Least reviewed' },
  { key: 'name', label: 'Name (A–Z)' },
  { key: 'name_desc', label: 'Name (Z–A)' },
];

// How many team cards a page of the list shows. The full filtered list is
// fetched from the server; this just slices it into pages the user can step
// through (the API has no pagination, and the community feed is small enough
// that slicing client-side is simpler and avoids a second round-trip).
const PAGE_SIZE = 10;

// The set of page tabs to show: the first and last pages, a window of pages
// around the current one, and an ellipsis ("…") for any gap. This keeps the
// row short enough to fit a phone screen even with many pages, while always
// showing the ends and the pages right next to the current one.
function pageItems(current: number, total: number): (number | '…')[] {
  if (total <= 7) {
    return Array.from({ length: total }, (_, i) => i + 1);
  }
  const items: (number | '…')[] = [1];
  const lo = Math.max(2, current - 2);
  const hi = Math.min(total - 1, current + 2);
  if (lo > 2) items.push('…');
  for (let n = lo; n <= hi; n++) items.push(n);
  if (hi < total - 1) items.push('…');
  items.push(total);
  return items;
}

export function CommunityTeamsPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [teams, setTeams] = useState<CommunityTeam[] | null>(null);
  const [ownerView, setOwnerView] = useState<CommunityTeam | null>(null);
  const [list, setList] = useState<PokemonEntry[]>([]);
  const [listReady, setListReady] = useState(false);
  const [q, setQ] = useState('');
  const [game, setGame] = useState('');
  const [gimmick, setGimmick] = useState('');
  const [sort, setSort] = useState('newest');
  // Rating filter: '' = any, 'none' = unrated, '1'..'5' = that many stars up
  // to just under the next (4 → 4.0 to 4.9; 5 → exactly 5.0).
  const [ratingF, setRatingF] = useState('');
  // The page of the list currently shown (1-based). Changing any filter starts
  // back on the first page, since the result set has changed.
  const [page, setPage] = useState(1);
  const [busyExport, setBusyExport] = useState('');
  // The top of the card list, so a page change can scroll back to it.
  const listTopRef = useRef<HTMLDivElement>(null);
  // The pokemon filter data ({name: {x: gender, f: form kind, ...}}) that
  // drives the slot corner badges (gender top-left, gimmick bottom-left).
  const [monFilters, setMonFilters] = useState<Record<string, FilterEntry>>({});
  // The viewer's own star for each team (code -> stars), so a click updates
  // the stars immediately and the average re-reads from the server.
  const [myStars, setMyStars] = useState<Record<string, number>>({});

  // The sprite each member shows in its slot, from the local Pokémon list.
  const spriteMap = useMemo(
    () => new Map(list.map((p) => [p.name, p.sprite])),
    [list],
  );
  const spriteFor = useCallback((name: string) => spriteMap.get(name), [spriteMap]);

  useEffect(() => {
    api.pokemonList()
      .then((l) => setList(l))
      .catch(() => { /* grid just loses its icons */ })
      .finally(() => setListReady(true));
    api.filterData('pokemon')
      .then((g) => setMonFilters(g))
      .catch(() => { /* without it the slot badges just don't show */ });
  }, []);

  // Refetch whenever a control changes. A short debounce on the search box
  // so it doesn't fire on every keystroke.
  useEffect(() => {
    let cancelled = false;
    const t = setTimeout(() => {
      api.communityTeams({ q, game, gimmick, sort })
        .then((r) => {
          if (cancelled) return;
          setTeams(r);
          // Remember the viewer's own stars for the teams they have rated, so
          // the star they chose lights up (and clicking it clears the rating)
          // after a refresh, not just right after the click.
          const mine: Record<string, number> = {};
          for (const team of r) {
            if (team.my_rating != null) mine[team.code] = team.my_rating;
          }
          setMyStars(mine);
        })
        .catch(() => { if (!cancelled) setTeams([]); });
    }, q ? 250 : 0);
    return () => { cancelled = true; clearTimeout(t); };
  }, [q, game, gimmick, sort]);

  // A filter change (search / game / gimmick / sort) is a new result set, so
  // start back on the first page. This watches only the filters — clicking a
  // page tab changes `page`, not these, so paging never resets to page 1.
  useEffect(() => {
    setPage(1);
  }, [q, game, gimmick, sort, ratingF]);

  // Does a team fall in a rating filter bucket ('' any, 'none', '1'..'5')?
  const inBucket = (t: CommunityTeam, key: string) => {
    if (!key) return true;
    if (key === 'none') return t.rating == null;
    if (t.rating == null) return false;
    const n = parseInt(key, 10);
    return n === 5 ? t.rating >= 5 : t.rating >= n && t.rating < n + 1;
  };

  // The teams left after the rating filter (done here, on the loaded list).
  const visible = useMemo(() => {
    if (!teams) return null;
    return teams.filter((t) => inBucket(t, ratingF));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [teams, ratingF]);

  // How many loaded teams each rating option would show.
  const ratingCounts = useMemo(() => {
    const out: Record<string, number> = {};
    ['', '5', '4', '3', '2', '1', 'none'].forEach((k) => {
      out[k] = teams ? teams.filter((t) => inBucket(t, k)).length : 0;
    });
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [teams]);

  // The slice of the list shown on the current page.
  const pageData = useMemo(() => {
    if (!visible) return [];
    const start = (page - 1) * PAGE_SIZE;
    return visible.slice(start, start + PAGE_SIZE);
  }, [visible, page]);

  const pageCount = visible ? Math.max(1, Math.ceil(visible.length / PAGE_SIZE)) : 1;

  const withSprites = (t: CommunityTeam): CommunityTeam => ({
    ...t,
    members: (t.members || []).map((m) => {
      const sprite = m.sprite || (m.name ? spriteFor(m.name) : undefined);
      return {
        ...m,
        sprite,
        // A shiny member shows the shiny 3D HOME render, not the normal one.
        sprite_shiny: m.sprite_shiny || (sprite ? homeShinyUrl(sprite) : undefined),
      };
    }),
  });

  // Click a star to rate (or re-rate) a team; clicking the star you already
  // chose clears the rating (stars: 0). A logged-out viewer is told to log in.
  // The average beside the stars re-reads from the server.
  const rate = async (t: CommunityTeam, stars: number) => {
    if (!user) {
      navigate('/login?returnTo=' + encodeURIComponent(location.pathname));
      return;
    }
    setMyStars((prev) => ({ ...prev, [t.code]: stars })); // optimistic
    try {
      await api.rateSharedTeam(t.code, stars);
      // Re-read so the average + count update.
      const fresh = await api.communityTeams();
      setTeams((prev) => prev
        ? prev.map((x) => x.code === t.code
          ? { ...x, rating: fresh.find((y) => y.code === t.code)?.rating ?? x.rating,
              rating_count: fresh.find((y) => y.code === t.code)?.rating_count ?? x.rating_count }
          : x)
        : prev);
    } catch {
      setMyStars((prev) => {
        const next = { ...prev };
        delete next[t.code];
        return next;
      });
    }
  };

  // Download a community team as a Pokémon Showdown team file.
  const exportShowdown = async (t: CommunityTeam) => {
    const members = (t.members || []).filter((m) => m.name);
    if (!members.length) return;
    setBusyExport(t.code);
    try {
      const text = await teamToShowdown(members as TeamMember[], { name: t.name, game: t.game });
      const slug = (t.name.trim() || 'community-team').toLowerCase().replace(/\s+/g, '-');
      downloadText(slug + '.txt', text);
    } catch {
      /* the export just fails quietly */
    } finally {
      setBusyExport('');
    }
  };

  const gameLabel = (key?: string) =>
    GAME_OPTIONS.find((g) => g.key === key)?.label || (key ? cap(key) : 'All games');

  // Move to a page and bring the top of the list back into view.
  const changePage = (n: number) => {
    const target = Math.min(Math.max(1, n), pageCount);
    if (target === page) return;
    setPage(target);
    listTopRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <section className="search-section community-teams-page">
      <div className="team-builder-head">
        <h1>Community Teams</h1>
      </div>

      <div className="community-teams-controls">
        <input
          className="community-teams-search"
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search by team, Pokémon, or trainer…"
          aria-label="Search community teams"
        />
        <select
          className="community-teams-select"
          value={game}
          onChange={(e) => setGame(e.target.value)}
          aria-label="Filter by game"
        >
          <option value="">All games</option>
          {GAME_OPTIONS.map((g) => (
            <option key={g.key} value={g.key}>{g.label}</option>
          ))}
        </select>
        <select
          className="community-teams-select"
          value={gimmick}
          onChange={(e) => setGimmick(e.target.value)}
          aria-label="Filter by gimmick"
        >
          <option value="">Any gimmick</option>
          {GIMMICKS.map((g) => (
            <option key={g.key} value={g.key}>{g.label}</option>
          ))}
        </select>
        <select
          className="community-teams-select"
          value={ratingF}
          onChange={(e) => setRatingF(e.target.value)}
          aria-label="Filter by rating"
        >
          <option value="">Any rating ({ratingCounts['']})</option>
          <option value="5">5 stars ({ratingCounts['5']})</option>
          <option value="4">4 stars ({ratingCounts['4']})</option>
          <option value="3">3 stars ({ratingCounts['3']})</option>
          <option value="2">2 stars ({ratingCounts['2']})</option>
          <option value="1">1 star ({ratingCounts['1']})</option>
          <option value="none">Unrated ({ratingCounts['none']})</option>
        </select>
        <select
          className="community-teams-select"
          value={sort}
          onChange={(e) => setSort(e.target.value)}
          aria-label="Sort"
        >
          {SORTS.map((s) => (
            <option key={s.key} value={s.key}>{s.label}</option>
          ))}
        </select>
      </div>

      {!visible || !listReady ? (
        <p className="empty">Loading…</p>
      ) : visible.length === 0 ? (
        <p className="empty">
          {q || game || gimmick || ratingF
            ? 'No community teams match those filters.'
            : 'No community teams yet. Share one from the Team Builder!'}
        </p>
      ) : (
        <>
        <div className="teams-list community-teams-list" ref={listTopRef}>
          {pageData.map((t) => (
            <div className="team-card community-team-card" key={t.code}>
              <div className="team-card-head community-team-head">
                <div className="community-team-title">
                  <h3>{cap(t.name)}</h3>
                  <span className="community-team-meta">
                    <button
                      type="button"
                      className="owner-chip"
                      onClick={() => setOwnerView(t)}
                      title="View profile"
                    >
                      <UserAvatar src={t.owner_avatar} name={t.owner_name} />
                      <b>{cap(t.owner_name)}</b>
                    </button>
                    {' · '}
                    {gameLabel(t.game)}
                  </span>
                </div>
                <div
                  className="community-team-rating"
                  title={user ? 'Rate this team' : 'Sign in to rate this team'}
                >
                  <span
                    className={'community-team-stars' + (user ? '' : ' locked')}
                    aria-hidden="true"
                  >
                    {/* The stars the viewer has chosen (0 = none); before they
                        have, fall back to the team's average. Anonymous
                        visitors can't rate, so the stars are disabled. */}
                    {(() => {
                      const mine = t.code in myStars ? myStars[t.code] : null;
                      const lit = mine != null
                        ? mine
                        : Math.round(t.rating || 0);
                      return [1, 2, 3, 4, 5].map((n) => (
                        <button
                          key={n}
                          type="button"
                          className={'community-team-star' +
                            (n <= lit ? ' on' : '')}
                          aria-label={
                            !user
                              ? 'Sign in to rate'
                              : mine === n
                                ? 'Remove your rating'
                                : 'Rate ' + n + (n === 1 ? '' : 's') + ' out of 5'
                          }
                          onClick={() => rate(t, mine === n ? 0 : n)}
                        >
                          ★
                        </button>
                      ));
                    })()}
                  </span>
                  <span className="community-team-rating-num">
                    {t.rating != null
                      ? t.rating.toFixed(1) + ' ' + (t.rating_count || 0) + (t.rating_count === 1 ? ' rating' : ' ratings')
                      : 'No ratings yet'}
                  </span>
                </div>
              </div>
              <TeamSlotGrid
                members={withSprites(t).members}
                types={t.types}
                filters={monFilters}
              />
              <div className="team-card-actions community-team-actions">
                <Link className="btn btn-sm" to={'/team/builder?open=' + encodeURIComponent(t.code)}>
                  Open in team builder
                </Link>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => exportShowdown(t)}
                  disabled={busyExport === t.code}
                >
                  {busyExport === t.code ? 'Preparing…' : 'Export team to file'}
                </button>
              </div>
            </div>
          ))}
        </div>
        {pageCount > 1 && (
          <Pagination
            page={page}
            pageCount={pageCount}
            total={visible.length}
            onPage={changePage}
          />
        )}
        </>
      )}
      {ownerView && (
        <UserOverlay
          name={cap(ownerView.owner_name)}
          avatar={ownerView.owner_avatar}
          joined={ownerView.owner_joined}
          loadLarge={() => api.communityTeamAvatar(ownerView.code).then((r) => r.avatar)}
          onClose={() => setOwnerView(null)}
        />
      )}
    </section>
  );
}

// A row of page tabs (1 … N) with prev / next controls, plus a "showing X–Y
// of N" line. Only shown when there is more than one page of teams.
function Pagination({
  page,
  pageCount,
  total,
  onPage,
}: {
  page: number;
  pageCount: number;
  total: number;
  onPage: (n: number) => void;
}) {
  const start = (page - 1) * PAGE_SIZE + 1;
  const end = Math.min(page * PAGE_SIZE, total);
  return (
    <nav
      className="community-teams-pager"
      aria-label="Community teams pages"
    >
      <button
        type="button"
        className="pager-btn"
        onClick={() => onPage(page - 1)}
        disabled={page <= 1}
        aria-label="Previous page"
      >
        ‹
      </button>
      <div className="pager-tabs" role="tablist" aria-label="Page">
        {pageItems(page, pageCount).map((item, i) =>
          item === '…' ? (
            <span key={'e' + i} className="pager-ellipsis" aria-hidden="true">
              …
            </span>
          ) : (
            <button
              key={item}
              type="button"
              role="tab"
              aria-selected={item === page}
              aria-label={'Page ' + item}
              className={'pager-tab' + (item === page ? ' active' : '')}
              onClick={() => onPage(item)}
            >
              {item}
            </button>
          )
        )}
      </div>
      <button
        type="button"
        className="pager-btn"
        onClick={() => onPage(page + 1)}
        disabled={page >= pageCount}
        aria-label="Next page"
      >
        ›
      </button>
      <span className="pager-count">
        Showing {start}–{end} of {total}
      </span>
    </nav>
  );
}
