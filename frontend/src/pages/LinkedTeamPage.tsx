import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router';
import {
  api, type FilterEntry, type PokemonEntry, type TeamCoverage, type TeamMember,
} from '../api/client';
import { cap } from '../lib/shared';
import { decodeTeam } from '../lib/teamLink';
import { TeamSlotGrid } from '../components/TeamSlotGrid';
import { TeamTypeCoverage } from '../components/TeamTypeCoverage';

// A team shared by link: the team is inside the link itself (nothing stored
// on the server, no account needed).
export function LinkedTeamPage() {
  const { data } = useParams<{ data: string }>();
  const [team, setTeam] = useState<{ name: string; members: TeamMember[] } | null>(null);
  const [missing, setMissing] = useState(false);
  const [cov, setCov] = useState<TeamCoverage | null>(null);
  const [list, setList] = useState<PokemonEntry[]>([]);
  const [listReady, setListReady] = useState(false);
  const [monFilters, setMonFilters] = useState<Record<string, FilterEntry>>({});

  useEffect(() => {
    if (!data) return;
    let cancelled = false;
    decodeTeam(data).then((t) => {
      if (cancelled) return;
      if (!t) { setMissing(true); return; }
      setTeam(t);
      api.teamCoverage(t.members)
        .then((c) => { if (!cancelled) setCov(c); })
        .catch(() => { /* the chart just stays empty */ });
    });
    api.pokemonList()
      .then((l) => { if (!cancelled) setList(l); })
      .catch(() => { /* grid loses its icons */ })
      .finally(() => { if (!cancelled) setListReady(true); });
    api.filterData('pokemon')
      .then((g) => { if (!cancelled) setMonFilters(g); })
      .catch(() => { /* slot badges just don't show */ });
    return () => { cancelled = true; };
  }, [data]);

  if (missing) {
    return (
      <section className="search-section">
        <h1>Shared team</h1>
        <p className="empty">This share link doesn't look right. It may have been cut off when it was copied.</p>
      </section>
    );
  }
  if (!team || !listReady) {
    return <section className="search-section"><p className="empty">Loading…</p></section>;
  }

  const spriteMap = new Map(list.map((p) => [p.name, p.sprite]));
  const members = team.members.map((m) => ({
    ...m,
    sprite: m.sprite || spriteMap.get(m.name),
  }));

  return (
    <section className="search-section shared-team">
      <div className="shared-team-head">
        <h1>{cap(team.name)}</h1>
        <div className="shared-team-side">
          <Link className="btn btn-sm" to={'/team/builder?link=' + encodeURIComponent(data!)}>
            Open in team builder
          </Link>
        </div>
      </div>
      <div className="team-builder-layout">
        <div className="team-builder-main">
          <TeamSlotGrid members={members} types={cov?.types} filters={monFilters} />
        </div>
        <aside className="team-builder-coverage">
          <h2>Type coverage</h2>
          {cov && <TeamTypeCoverage coverage={cov} members={members} />}
        </aside>
      </div>
    </section>
  );
}
