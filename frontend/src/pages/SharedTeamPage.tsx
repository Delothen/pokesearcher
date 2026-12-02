import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import {
  api, type FilterEntry, type PokemonEntry, type SharedTeamView,
} from '../api/client';
import { useAuth } from '../context/AuthContext';
import { cap } from '../lib/shared';
import { TeamSlotGrid } from '../components/TeamSlotGrid';
import { TeamTypeCoverage } from '../components/TeamTypeCoverage';
import '../styles/pages/SharedTeam.css';

// A shared team, viewed by its code. No login needed — the link is the key.
export function SharedTeamPage() {
  const navigate = useNavigate();
  const { code } = useParams<{ code: string }>();
  const { user } = useAuth();
  const [shared, setShared] = useState<SharedTeamView | null>(null);
  const [missing, setMissing] = useState(false);
  const [list, setList] = useState<PokemonEntry[]>([]);
  const [listReady, setListReady] = useState(false);
  // The pokemon filter data, for the slot corner badges (gender / gimmick).
  const [monFilters, setMonFilters] = useState<Record<string, FilterEntry>>({});
  // The viewer's own 1–5 star pick (the server's my_rating, kept local so a
  // click updates the stars immediately).
  const [myStars, setMyStars] = useState(0);
  const [ratingMsg, setRatingMsg] = useState('');
  const [wantLogin, setWantLogin] = useState(false);

  useEffect(() => {
    if (!code) return;
    let cancelled = false;
    api.sharedTeam(code)
      .then((s) => { if (!cancelled) setShared(s); })
      .catch(() => { if (!cancelled) setMissing(true); });
    api.pokemonList()
      .then((l) => { if (!cancelled) setList(l); })
      .catch(() => { /* grid loses its icons */ })
      .finally(() => { if (!cancelled) setListReady(true); });
    api.filterData('pokemon')
      .then((g) => { if (!cancelled) setMonFilters(g); })
      .catch(() => { /* without it the slot badges just don't show */ });
    return () => { cancelled = true; };
  }, [code]);

  // Adopt the server's copy of the viewer's rating once the team loads.
  useEffect(() => {
    if (shared) setMyStars(shared.my_rating || 0);
  }, [shared]);

  // Click a star to rate (or re-rate) the team. A logged-out viewer is
  // told to log in instead of losing the page.
  const rate = async (stars: number) => {
    if (!code) return;
    if (!user) {
      setWantLogin(true);
      return;
    }
    setMyStars(stars); // optimistic: the stars fill in right away
    setRatingMsg('');
    try {
      const r = await api.rateSharedTeam(code, stars);
      setMyStars(r.my_rating);
      setRatingMsg('Thanks — your rating is in.');
    } catch (e) {
      setMyStars(shared?.my_rating || 0); // roll back
      setRatingMsg(
        e instanceof Error && /401/.test(e.message)
          ? 'Log in to rate this team.'
          : 'Could not save your rating.',
      );
    }
  };

  if (missing) {
    return (
      <section className="search-section">
        <h1>Shared team</h1>
        <p className="empty">
          This share link doesn't look right. The team may have been
          unshared, or the code is a typo.
        </p>
      </section>
    );
  }

  if (!shared || !listReady) {
    return <section className="search-section"><p className="empty">Loading…</p></section>;
  }

  // Fill in a sprite for each member from the local Pokémon list.
  const spriteMap = new Map(list.map((p) => [p.name, p.sprite]));
  const members = shared.members.map((m) => ({
    ...m,
    sprite: m.sprite || spriteMap.get(m.name),
  }));

  const rating = shared.rating;
  const count = shared.rating_count || 0;

  return (
    <section className="search-section shared-team">
      <div className="shared-team-head">
        <h1>{cap(shared.name)}</h1>
        <div className="shared-team-side">
          <Link className="btn btn-sm" to={'/team/builder?open=' + encodeURIComponent(code!)}>
            Open in team builder
          </Link>
          <div className="shared-team-rate" title="Rate this team">
            {[1, 2, 3, 4, 5].map((n) => (
              <button
                key={n}
                type="button"
                className={'star' + (n <= myStars ? ' star-on' : '')}
                aria-label={'Rate ' + n + (n === 1 ? '' : 's') + ' out of 5'}
                onClick={() => rate(n)}
              >
                ★
              </button>
            ))}
            <span className="shared-team-rate-count">
              {count
                ? (rating != null ? rating.toFixed(1) + ' ' : '') + count + (count === 1 ? ' rating' : ' ratings')
                : 'No ratings yet'}
            </span>
          </div>
        </div>
      </div>
      <p className="shared-team-by">
        Shared by {cap(shared.owner_name)}
      </p>
      {ratingMsg && <p className="team-msg team-msg-ok">{ratingMsg}</p>}
      {wantLogin && !user && (
        <div className="team-save-prompt">
          <p>Rate this team from your account.</p>
          <div className="team-save-prompt-actions">
            <button
              type="button"
              className="btn"
              onClick={() => {
                setWantLogin(false);
                navigate('/login?returnTo=' +
                  encodeURIComponent(location.pathname));
              }}
            >
              Log in
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              onClick={() => {
                setWantLogin(false);
                navigate('/register?returnTo=' +
                  encodeURIComponent(location.pathname));
              }}
            >
              Create account
            </button>
          </div>
        </div>
      )}

      <div className="team-builder-layout">
        <div className="team-builder-main">
          <TeamSlotGrid
            members={members}
            types={shared.types}
            filters={monFilters}
          />
        </div>
        <aside className="team-builder-coverage">
          <h2>Type coverage</h2>
          <TeamTypeCoverage
            coverage={{ coverage: shared.coverage, types: shared.types, taken: shared.taken, dealt: shared.dealt }}
            members={members}
          />
        </aside>
      </div>
    </section>
  );
}
