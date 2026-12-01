import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';
import {
  api,
  type MoveDetail,
} from '../api/client';
import { WIDEST_GAME_LABEL } from '../lib/games';
import { cap, fmtPriority, pageMemory } from '../lib/shared';
import { slugLabel } from '../lib/slugLabel';
import { NameSearchBox } from '../components/NameSearchBox';
import { LastSearchChip } from '../components/LastSearchChip';
import { useAuth } from '../context/AuthContext';
import { TypeBadge } from '../components/TypeBadge';
import { SaveToggle } from '../components/SaveToggle';
import { MonTable } from '../components/MonTable';
import '../styles/pages/Moves.css';

export function MovesPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const q = (params.get('q') || '').trim();

  const [list, setList] = useState<string[]>([]);
  const [types, setTypes] = useState<Record<string, string>>({});
  const [detail, setDetail] = useState<MoveDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const { recordLastSearch } = useAuth();

  useEffect(() => {
    let cancelled = false;
    const CHUNK = 50;   // backend caps at 60 names per request
    api
      .moveList()
      .then((d) => {
        const sorted = d.slice().sort((a, b) => a.localeCompare(b));
        if (cancelled) return;
        setList(sorted);
        // Fetch each move's type in chunks so the suggestions can show a
        // type badge in the left slot (the backend caches these lookups).
        // Types from the last visit show at once; the server fills in the
        // rest (types_only answers from its cache and looks up the missing
        // moves in the background, so those are asked again a few times).
        const map: Record<string, string> = {};
        try {
          Object.assign(map, JSON.parse(localStorage.getItem('moveTypes') || '{}'));
        } catch { /* no saved types */ }
        setTypes({ ...map });
        const save = () => {
          try { localStorage.setItem('moveTypes', JSON.stringify(map)); } catch { /* full */ }
        };
        for (let i = 0; i < sorted.length; i += CHUNK) {
          const chunk = sorted.slice(i, i + CHUNK);
          const load = (tries: number): Promise<void> =>
            api.moveMeta(chunk, '', true)
              .then((r) => {
                if (cancelled) return;
                for (const [k, v] of Object.entries(r.moves || {})) {
                  if (v.type) map[k] = v.type;
                }
                setTypes({ ...map });
                save();
                if (chunk.some((n) => !map[n]) && tries > 0) {
                  setTimeout(() => load(tries - 1), 3000);
                }
              })
              .catch(() => {
                if (tries > 0 && !cancelled) setTimeout(() => load(tries - 1), 3000);
              });
          load(6);
        }
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!q) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .move(q)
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
      <h1>Search a Move</h1>
      <NameSearchBox
        kind="move"
        items={list}
        placeholder="Type a move name…"
        initialValue={q}
        typeFor={(name) => types[name]}
        onSearch={(name) => {
          recordLastSearch({ kind: 'move', name });
          navigate('/moves?q=' + encodeURIComponent(name));
        }}
      />
      <LastSearchChip kind="move" visible={!loading && !detail?.move} />
      {loading && <p className="empty">Loading…</p>}
      {!loading && !detail && q && (
        <p className="empty">
          No move found for “{slugLabel(q, 'move')}”. Try another name.
        </p>
      )}
      {detail?.move && <MoveCard key={detail.move.name} move={detail.move} />}
    </section>
  );
}

function MoveCard({ move }: { move: NonNullable<MoveDetail['move']> }) {
  const [gen, setGen] = useState('');
  const games = move.games || [];

  useEffect(() => {
    const saved = pageMemory.get('game');
    if (saved && games.some((g) => g.key === saved)) {
      setGen(saved);
      return;
    }
    setGen(games[0]?.key || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [move.name]);

  useEffect(() => {
    if (gen) pageMemory.set('game', gen);
  }, [gen]);

  const g = games.find((x) => x.key === gen) || null;
  const power = g ? g.power ?? '—' : move.power ?? '—';
  const accuracy =
    g && g.accuracy != null
      ? g.accuracy + '%'
      : move.accuracy != null
        ? move.accuracy + '%'
        : '—';
  const pp = g ? g.pp ?? '—' : move.pp ?? '—';
  const tm = g?.tm || '';
  const notAvailable = (v?: string) => !v || /^n\/a$/i.test(v);
  const buy = g?.tm_price || (g?.tm_cost ? '₽' + g.tm_cost : '');
  const priceParts: string[] = [];
  if (g?.tm) {
    if (buy)
      priceParts.push(
        'Purchase price: ' + (notAvailable(buy) ? 'not sold in shops' : buy),
      );
    if (!notAvailable(g.tm_sell)) priceParts.push('Sell price: ' + g.tm_sell);
  }
  const whereLines = (g?.tm_where || '').split('\n').filter(Boolean);

  return (
    <article className="pokemon-card">
      <div
        className={
          'game-select-row' + (games.length ? ' game-fav-row' : ' title-fav-row')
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
              {games.map((gg) => (
                <option key={gg.key} value={gg.key}>{gg.label}</option>
              ))}
            </select>
          </span>
        ) : (
          <h2 className="pokemon-title">
            {slugLabel(move.name, 'move')}{' '}
            {move.id != null && <span className="dex">#{move.id}</span>}
          </h2>
        )}
        <SaveToggle
          kind="move"
          game={gen}
          id={String(move.id ?? move.name)}
          name={move.name}
        />
      </div>

      {games.length > 0 && (
        <h2 className="pokemon-title">
          {slugLabel(move.name, 'move')}{' '}
          {move.id != null && <span className="dex">#{move.id}</span>}
        </h2>
      )}

      <div className="types">
        {g?.type || move.type ? (
          <TypeBadge type={(g?.type || move.type) as string} />
        ) : null}
      </div>

      <ul className="stats">
        <li>
          <span>Power</span>
          <b>{power}</b>
        </li>
        <li>
          <span>Accuracy</span>
          <b>{accuracy}</b>
        </li>
        <li>
          <span>PP</span>
          <b>{pp}</b>
        </li>
        <li>
          <span>Move type</span>
          <b className={'mm-cat-' + move.damage_class}>
            {move.damage_class ? cap(move.damage_class) : '—'}
          </b>
        </li>
        <li>
          <span>Priority</span>
          <b>{fmtPriority(move.priority)}</b>
        </li>
        {tm && (
          <li>
            <span>TM / HM</span>
            <b>{tm}</b>
          </li>
        )}
      </ul>

      {tm && (
        <div className="move-tm-box">
          <h3>TM / HM details</h3>
          {priceParts.length > 0 && (
            <p className="move-tm-line">{priceParts.join(' · ')}</p>
          )}
          <div className="move-tm-line">
            {whereLines.length ? (
              <>
                <strong>Where to find it</strong>
                <ul className="gi-list">
                  {whereLines.map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              </>
            ) : (
              'No location is listed for ' + tm + ' in this game.'
            )}
          </div>
          {move.tm_table && move.tm_table.length > 0 && (
            <details className="move-tm-all">
              <summary>TM number in every game</summary>
              <table className="gi-table">
                <thead>
                  <tr>
                    <th>Game</th>
                    <th>Machine</th>
                    <th>Price</th>
                  </tr>
                </thead>
                <tbody>
                  {move.tm_table.map((t, i) => (
                    <tr key={i}>
                      <td>{t.game}</td>
                      <td>{t.tm}</td>
                      <td>
                        {t.price === 'N/A'
                          ? 'Not sold'
                          : t.price || (t.cost ? '₽' + t.cost : '—')}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}
        </div>
      )}

      {(g?.effect || move.effect) && (
        <div className="move-effect-box">
          <h3>Effect</h3>
          <p className="move-effect">{g?.effect || move.effect}</p>
        </div>
      )}

      {move.learned_by && move.learned_by.length > 0 && (
        <MonTable
          mons={move.learned_by}
          title="Pokémon that learn this move"
        />
      )}
    </article>
  );
}
