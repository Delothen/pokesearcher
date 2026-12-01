import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';
import {
  api,
  type AbilityDetail,
} from '../api/client';
import { pageMemory } from '../lib/shared';
import { WIDEST_GAME_LABEL } from '../lib/games';
import { slugLabel } from '../lib/slugLabel';
import { NameSearchBox } from '../components/NameSearchBox';
import { LastSearchChip } from '../components/LastSearchChip';
import { useAuth } from '../context/AuthContext';
import { SaveToggle } from '../components/SaveToggle';
import { MonTable } from '../components/MonTable';

export function AbilitiesPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const q = (params.get('q') || '').trim();

  const [list, setList] = useState<string[]>([]);
  const [detail, setDetail] = useState<AbilityDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const { recordLastSearch } = useAuth();

  useEffect(() => {
    api
      .abilityList()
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
      .ability(q)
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
      <h1>Search an Ability</h1>
      <NameSearchBox
        kind="ability"
        items={list}
        placeholder="Type an ability name…"
        initialValue={q}
        onSearch={(name) => {
          recordLastSearch({ kind: 'ability', name });
          navigate('/abilities?q=' + encodeURIComponent(name));
        }}
      />
      <LastSearchChip kind="ability" visible={!loading && !detail?.ability} />
      {loading && <p className="empty">Loading…</p>}
      {!loading && !detail && q && (
        <p className="empty">No ability found for “{slugLabel(q, 'ability')}”.</p>
      )}
      {detail?.ability && (
        <AbilityCard key={detail.ability.name} ability={detail.ability} />
      )}
    </section>
  );
}

function AbilityCard({
  ability,
}: {
  ability: NonNullable<AbilityDetail['ability']>;
}) {
  const [gen, setGen] = useState('');
  const games = ability.games || [];

  useEffect(() => {
    const saved = pageMemory.get('game');
    if (saved && games.some((g) => g.key === saved)) {
      setGen(saved);
      return;
    }
    setGen(games[0]?.key || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ability.name]);

  useEffect(() => {
    if (gen) pageMemory.set('game', gen);
  }, [gen]);

  return (
    <article className="pokemon-card">
      <div
        className={
          'game-select-row' +
          (games.length ? ' game-fav-row' : ' title-fav-row')
        }
      >
        {games.length ? (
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
              {games.map((g) => (
                <option key={g.key} value={g.key}>{g.label}</option>
              ))}
            </select>
          </span>
        ) : (
          <h2 className="pokemon-title">{slugLabel(ability.name, 'ability')}</h2>
        )}
        <SaveToggle
          kind="ability"
          game={gen}
          id={ability.name}
          name={ability.name}
        />
      </div>

      {games.length > 0 && (
        <h2 className="pokemon-title">{slugLabel(ability.name, 'ability')}</h2>
      )}

      <div className="move-effect-box">
        <h3>Effect</h3>
        <p className="move-effect">
          {games.find((x) => x.key === gen)?.effect
            || ability.effect || 'No effect text available.'}
        </p>
      </div>

      {ability.pokemon && ability.pokemon.length > 0 ? (
        <MonTable
          mons={ability.pokemon}
          title="Pokémon with this ability"
          showHidden
          game={gen}
        />
      ) : (
        <div className="move-effect-box">
          <h3>Pokémon with this ability</h3>
          <p className="move-effect">
            No Pokémon list available for this ability.
          </p>
        </div>
      )}
    </article>
  );
}
