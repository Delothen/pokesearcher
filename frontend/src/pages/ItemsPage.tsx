import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import {
  api,
  type ItemDetail,
  type MoveMeta,
} from '../api/client';
import { cap, pageMemory } from '../lib/shared';
import { ANYTHING_GOES } from '../lib/games';
import { slugLabel } from '../lib/slugLabel';
import { NameSearchBox } from '../components/NameSearchBox';
import { LastSearchChip } from '../components/LastSearchChip';
import { useAuth } from '../context/AuthContext';
import { TypeBadge } from '../components/TypeBadge';
import { SaveToggle } from '../components/SaveToggle';
import { MonTable, type Mon } from '../components/MonTable';
import '../styles/pages/Items.css';

const ITEM_BASE =
  'https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/items/';

export function ItemsPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const q = (params.get('q') || '').trim();

  const [list, setList] = useState<string[]>([]);
  const [detail, setDetail] = useState<ItemDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const { recordLastSearch } = useAuth();
  // Start the item search on the selected game (none for All games / Anything goes).
  const [startGame] = useState(() => {
    const g = pageMemory.get('game');
    return g && g !== ANYTHING_GOES ? { game: g } : undefined;
  });

  useEffect(() => {
    api
      .itemList()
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
      .item(q)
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
      <h1>Search an Item</h1>
      <NameSearchBox
        kind="item"
        items={list}
        placeholder="Type a battle item name…"
        initialValue={q}
        filterDefaults={startGame}
        iconFor={(name) => ITEM_BASE + name + '.png'}
        onSearch={(name) => {
          recordLastSearch({ kind: 'item', name });
          navigate('/items?q=' + encodeURIComponent(name));
        }}
      />
      <LastSearchChip kind="item" visible={!loading && !detail?.item} />
      {loading && <p className="empty">Loading…</p>}
      {!loading && !detail?.item && q && (
        <p className="empty">
          {detail?.not_battle
            ? '“' + slugLabel(q, 'item') + '” isn’t a battle item. This tab covers items that can ' +
              'be held in battle, or are used to evolve or change the form of a ' +
              'Pokémon (held items, berries, Mega Stones, Z-Crystals…).'
            : 'No item found for “' + slugLabel(q, 'item') + '”. Check the spelling, or pick a ' +
              'name from the suggestions.'}
        </p>
      )}
      {detail?.item && <ItemCard key={detail.item.name} item={detail.item} />}
    </section>
  );
}

function ItemCard({ item }: { item: NonNullable<ItemDetail['item']> }) {
  const [gen, setGen] = useState('');
  const [sprite, setSprite] = useState(item.hq_sprite || item.sprite || '');
  const games = item.games || [];
  const where = item.where || {};
  const spriteRef = useRef<HTMLImageElement>(null);

  useEffect(() => {
    const saved = pageMemory.get('game');
    if (saved && games.some((g) => g.key === saved)) {
      setGen(saved);
      return;
    }
    setGen(games[0]?.key || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item.name]);

  useEffect(() => {
    if (gen) pageMemory.set('game', gen);
  }, [gen]);

  const g = games.find((x) => x.key === gen) || null;
  const w = where[gen] || null;

  // The cost shown for the selected game (Champions uses Victory Points).
  const defaultCost = item.cost ? '₽' + item.cost : '—';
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
  const sell = w && w.sell && !/^n\/a$/i.test(w.sell) ? w.sell : '';

  // This game's art: try each candidate until one loads.
  useEffect(() => {
    const img = spriteRef.current;
    if (!img) return;
    const list = [
      ...(g?.sprites || []),
      ...(item.hq_sprite ? [item.hq_sprite] : []),
      ...(item.sprite ? [item.sprite] : []),
    ];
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

  const whereLines = w ? [
    ...w.finite.map((l) => ({ t: 'One-time', l })),
    ...w.repeatable.map((l) => ({ t: 'Repeatable', l })),
  ] : [];

  return (
    <article className="pokemon-card">
      <div
        className={
          'game-select-row' +
          (games.length ? ' game-fav-row' : ' title-fav-row')
        }
      >
        {games.length ? (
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
        ) : (
          <h2 className="pokemon-title">{slugLabel(item.name, 'item')}</h2>
        )}
        <SaveToggle
          kind="item"
          game={gen}
          id={item.name}
          name={item.name}
          sprite={sprite || undefined}
        />
      </div>

      {games.length > 0 && <h2 className="pokemon-title">{slugLabel(item.name, 'item')}</h2>}

      <div className="pokemon-top">
        <div className="pokemon-head">
          {(item.hq_sprite || item.sprite) && (
            <img
              ref={spriteRef}
              className="pokemon-sprite item-sprite"
              src={sprite}
              alt={cap(item.name)}
            />
          )}
          {(item.category || item.tags || []) && (
            <div className="types">
              {item.category && (
                <span className="type-badge">{cap(item.category)}</span>
              )}
              {(item.tags || []).map((t) => (
                <span
                  key={t.key}
                  className={'type-badge item-tag item-tag-' + t.key}
                >
                  {t.label}
                </span>
              ))}
            </div>
          )}
        </div>
      </div>

      <ul className="stats">
        <li>
          <span>Cost</span>
          <b>{cost}</b>
        </li>
        {sell && (
          <li>
            <span>Sell price</span>
            <b>{sell}</b>
          </li>
        )}
        <li>
          <span>Fling power</span>
          <b>{item.fling_power != null ? item.fling_power : '—'}</b>
        </li>
      </ul>

      {(g?.effect || item.effect) && (
        <div className="move-effect-box">
          <h3>Effect</h3>
          <p className="move-effect">{g?.effect || item.effect}</p>
        </div>
      )}

      <section className="cmp-section" id="item-where-section">
        <h3>Where to find it</h3>
        {Object.keys(where).length ? (
          whereLines.length ? (
            <>
              {['One-time', 'Repeatable'].map((t) => {
                const lines = whereLines.filter((x) => x.t === t);
                if (!lines.length) return null;
                return (
                  <div key={t}>
                    <h4 className="pd-sub">{t}</h4>
                    <ul className="gi-list">
                      {lines.map((x, i) => (
                        <li key={i}>{x.l}</li>
                      ))}
                    </ul>
                  </div>
                );
              })}
            </>
          ) : (
            <p className="empty">No locations are listed for this game.</p>
          )
        ) : item.where_loaded ? (
          <p className="empty">No location information was found for this item.</p>
        ) : (
          <p className="empty">
            Locations could not be loaded right now. Try again in a minute.
          </p>
        )}
      </section>

      {item.target_info && (
        <div className="move-effect-box" id="item-target-box">
          <MonTable
            mons={item.target_info.mons}
            title={item.target_info.title}
            game={gen}
          />
          <TargetNote
            kind={item.target_info.kind}
            mons={item.target_info.mons}
            game={gen}
            gameLabel={g?.label || 'this game'}
          />
        </div>
      )}

      {item.z_moves && (
        <div className="move-effect-box">
          <ZMoveTable
            from={item.z_moves.from}
            pokemon={item.z_moves.pokemon}
            moves={item.z_moves.moves}
          />
        </div>
      )}
    </article>
  );
}

// The line under the "Pokémon affected" table: which of them this item works
// on in the selected game.
function TargetNote({
  kind,
  mons,
  game,
  gameLabel,
}: {
  kind: string;
  mons: Mon[];
  game: string;
  gameLabel: string;
}) {
  const names = (mons || [])
    .filter((m) => (m.games || []).indexOf(game) !== -1)
    .map((m) => cap(m.label || m.name));
  const intro: Record<string, string> = {
    evolution: 'this item is used to evolve',
    mega: 'this item lets these Pokémon Mega Evolve',
    form: 'this item changes the form of',
  };
  const none: Record<string, string> = {
    evolution: 'this item is not used to evolve any Pokémon',
    mega: 'this item lets no Pokémon Mega Evolve',
    form: 'this item does not change the form of any Pokémon',
  };
  const text = names.length
    ? 'In ' + gameLabel + ', ' + (intro[kind] || 'this item works on') + ': ' +
      names.join(', ') + '.'
    : 'In ' + gameLabel + ', ' + (none[kind] || 'this item works on no Pokémon') + '.';
  return <p className="empty">{text}</p>;
}

// The Z-Moves a Z-Crystal creates, with type / category / power / accuracy
// filled in lazily from the move metadata.
function ZMoveTable({
  from,
  pokemon,
  moves,
}: {
  from: string;
  pokemon: string;
  moves: { name: string; label: string }[];
}) {
  const [search, setSearch] = useState('');
  const [meta, setMeta] = useState<Record<string, MoveMeta>>({});
  const asked = useRef<Record<string, boolean>>({});

  useEffect(() => {
    const names: string[] = [];
    for (const m of moves) {
      if (!meta[m.name] && !asked.current[m.name]) names.push(m.name);
    }
    if (!names.length) return;
    for (let i = 0; i < names.length; i += 40) {
      const chunk = names.slice(i, i + 40);
      chunk.forEach((n) => {
        asked.current[n] = true;
      });
      api
        .moveMeta(chunk)
        .then((d) => {
          setMeta((prev) => {
            const next = { ...prev };
            for (const n of chunk) {
              if (d.moves[n]) next[n] = d.moves[n];
              else delete asked.current[n];
            }
            return next;
          });
        })
        .catch(() => {
          chunk.forEach((n) => {
            delete asked.current[n];
          });
        });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [meta]);

  const q = search.toLowerCase().trim();
  const dashed = q.replace(/\s+/g, '-');
  const visible = moves.filter(
    (m) =>
      !q ||
      m.label.toLowerCase().indexOf(q) !== -1 ||
      m.name.indexOf(dashed) !== -1,
  );

  return (
    <section className="cmp-section moves-section">
      <h3>
        Z-Move it creates ({visible.length})
      </h3>
      <div className="search-wrapper mon-search-wrapper">
        <form
          className="search-form"
          onSubmit={(e) => e.preventDefault()}
        >
          <input
            type="text"
            value={search}
            placeholder="Search moves…"
            autoComplete="off"
            onChange={(e) => setSearch(e.target.value)}
          />
          <button type="submit" className="search-submit">Search</button>
        </form>
      </div>
      <div className="moves-list">
        <table className="mon-table zmove-table moves-table">
          <thead>
            <tr>
              <th className="zm-col-name">Move</th>
              <th className="zm-col-from">Upgrades</th>
              <th className="zm-col-by">Used by</th>
              <th className="mon-col-type">Type</th>
              <th className="zm-col-small">Cat.</th>
              <th className="zm-col-small">Power</th>
              <th className="zm-col-small">Acc.</th>
              <th className="zm-col-small">PP</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((m) => {
              const mm = meta[m.name];
              return (
                <tr key={m.name} className="move-row zmove-item">
                  <td>
                    <Link
                      className="move-link"
                      to={'/moves?q=' + encodeURIComponent(m.name)}
                    >
                      {m.label}
                    </Link>
                  </td>
                  <td>{from}</td>
                  <td>{pokemon}</td>
                  <td>{mm?.type ? <TypeBadge type={mm.type} /> : '—'}</td>
                  <td>
                    {mm?.category ? cap(mm.category) : '—'}
                  </td>
                  <td>{mm?.power == null ? '—' : mm.power}</td>
                  <td>
                    {mm?.accuracy == null
                      ? '—'
                      : mm.accuracy === 0
                        ? '—'
                        : mm.accuracy + '%'}
                  </td>
                  <td>{mm?.pp == null ? '—' : mm.pp}</td>
                </tr>
              );
            })}
            {!visible.length && (
              <tr>
                <td colSpan={8} className="empty">
                  No Z-Moves match that filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
