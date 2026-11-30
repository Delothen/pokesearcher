import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';
import { api, type NatureDetail } from '../api/client';
import { slugLabel } from '../lib/slugLabel';
import { NameSearchBox } from '../components/NameSearchBox';
import { LastSearchChip } from '../components/LastSearchChip';
import { SaveToggle } from '../components/SaveToggle';
import { useAuth } from '../context/AuthContext';

export function NaturesPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const q = (params.get('q') || '').trim();

  const [list, setList] = useState<string[]>([]);
  const [detail, setDetail] = useState<NatureDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const { recordLastSearch } = useAuth();

  useEffect(() => {
    api
      .natureList()
      .then((d) => setList(d.slice().sort((a, b) => a.localeCompare(b))))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!q) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .nature(q)
      .then((d) => {
        if (!cancelled) setDetail(d);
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

  return (
    <section className="search-section">
      <h1>Search a Nature</h1>
      {/* The Filter button on the search row narrows the suggestions by what
          a nature does (neutral / a stat up / down) — same toggle + above-the-
          row panel as the other search pages (the `nature` filter-data). */}
      <NameSearchBox
        kind="nature"
        items={list}
        placeholder="Type a nature name…"
        initialValue={q}
        onSearch={(name) => {
          recordLastSearch({ kind: 'nature', name });
          navigate('/natures?q=' + encodeURIComponent(name));
        }}
      />
      <LastSearchChip kind="nature" visible={!loading && !detail?.nature} />
      {loading && <p className="empty">Loading…</p>}
      {!loading && !detail?.nature && q && (
        <p className="empty">No nature found for “{slugLabel(q, 'ability')}”.</p>
      )}
      {detail?.nature && (
        <NatureCard key={detail.nature.name} nature={detail.nature} />
      )}
    </section>
  );
}

function NatureCard({
  nature,
}: {
  nature: NonNullable<NatureDetail['nature']>;
}) {
  const { boost, decrease, description } = nature;
  return (
    <article className="pokemon-card">
      <div className="title-fav-row game-fav-row">
        <h2 className="pokemon-title">{slugLabel(nature.name, 'ability')}</h2>
        <SaveToggle
          kind="nature"
          id={nature.name}
          name={slugLabel(nature.name, 'ability')}
        />
      </div>

      <div className="nature-effect-box">
        <h3>Effect</h3>
        <div className="nature-stats">
          {boost ? (
            <span className="nature-stat nature-stat-up">
              ↑ {boost} +10%
            </span>
          ) : (
            <span className="nature-stat nature-stat-none">
              No stat raised
            </span>
          )}
          {decrease ? (
            <span className="nature-stat nature-stat-down">
              ↓ {decrease} −10%
            </span>
          ) : (
            <span className="nature-stat nature-stat-none">
              No stat lowered
            </span>
          )}
        </div>
        <p className="move-effect">{description}</p>
      </div>
    </article>
  );
}
