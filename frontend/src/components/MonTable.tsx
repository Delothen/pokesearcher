import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router';
import { type FilterEntry } from '../lib/filters';
import { api } from '../api/client';
import { spriteChain } from '../lib/shared';
import { phStyle, markLoaded, markIfComplete } from '../lib/spritePlaceholder';
import { pokemonDisplayName } from '../lib/slugLabel';
import { FilterBar } from './FilterBar';
import { RowSpacer, useVirtualRows } from '../lib/useVirtualRows';
import { TypeBadge } from './TypeBadge';

export interface Mon {
  id: number;
  name: string;
  sprite: string;
  sprite_alt?: string;
  sprite_3d?: boolean;
  sprite_sm?: string;
  sprite_sm_alt?: string;
  label?: string;
  type1?: string;
  type2?: string;
  hidden?: boolean;
  games?: string[];
  dex?: number;
}

// "Pokémon that learn this move" / "Pokémon with this ability": a filterable
// table of Pokémon. `game`, when set, keeps only the rows that are in it
// (used on the ability page, where a game is selected).
export function MonTable({
  mons,
  title,
  showHidden = false,
  game = '',
}: {
  mons: Mon[];
  title: string;
  showHidden?: boolean;
  game?: string;
}) {
  const [search, setSearch] = useState('');
  const [allowed, setAllowed] = useState<Set<string> | null>(null);

  // The filter bar needs per-name filter data; fetch the Pokémon filter set
  // and keep only the entries for the names on this table.
  const [data, setData] = useState<Record<string, FilterEntry>>({});
  const namesKey = mons.map((m) => m.name).join(',');
  useEffect(() => {
    let cancelled = false;
    api
      .filterData('pokemon')
      .then((d) => {
        if (cancelled) return;
        const sub: Record<string, FilterEntry> = {};
        for (const n of namesKey.split(',')) if (d[n]) sub[n] = d[n];
        setData(sub);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [namesKey]);

  const q = search.toLowerCase().trim();
  const visible = mons.filter((m) => {
    if (game && m.games && m.games.indexOf(game) === -1) return false;
    if (q && m.name.indexOf(q) === -1) return false;
    if (allowed && !allowed.has(m.name)) return false;
    return true;
  });

  const vr = useVirtualRows<HTMLTableSectionElement>({ count: visible.length, estimate: 52 });

  const filterItems = useMemo(() => mons.map((m) => ({ name: m.name })), [mons]);
  const onFiltered = (list: { name: string }[]) => {
    setAllowed(new Set(list.map((x) => x.name)));
  };

  return (
    <section className="cmp-section moves-section">
      <h3>
        {title} ({visible.length})
      </h3>
      <div className="search-wrapper mon-search-wrapper">
        <form
          className="search-form"
          onSubmit={(e) => e.preventDefault()}
        >
          <FilterBar
            kind="pokemon"
            items={filterItems}
            onChange={onFiltered}
          />
          <input
            type="text"
            value={search}
            placeholder="Search Pokémon…"
            autoComplete="off"
            onChange={(e) => setSearch(e.target.value)}
          />
          <button type="submit" className="search-submit">Search</button>
        </form>
      </div>
      <div className="moves-list">
        <table className="mon-table">
          <thead>
            <tr>
              <th className="mon-col-num">#</th>
              <th className="mon-col-sprite">Sprite</th>
              <th className="mon-col-name">Pokémon</th>
              <th className="mon-col-type">Type 1</th>
              <th className="mon-col-type">Type 2</th>
              {showHidden && <th className="mon-col-hidden">Hidden ability</th>}
            </tr>
          </thead>
          <tbody ref={vr.ref}>
            <RowSpacer height={vr.padTop} cols={showHidden ? 6 : 5} />
            {visible.slice(vr.first, vr.last).map((m) => (
              <tr key={m.id} className="mon-item" data-vrow>
                <td className="mon-num">{m.dex ?? m.id}</td>
                <td className="mon-sprite-cell">
                  <img
                    ref={markIfComplete}
                    className={'mon-sprite sprite-ph' + (!m.sprite_sm && m.sprite_3d ? ' sprite-3d' : '')}
                    style={phStyle(m.label || pokemonDisplayName(m.name), { w: 48, h: 48, font: 9, max: 9 })}
                    onLoad={markLoaded}
                    src={m.sprite_sm || m.sprite}
                    alt={m.label || pokemonDisplayName(m.name)}
                    loading="lazy"
                    decoding="async"
                    onError={(e) => spriteChain(e.currentTarget, m.sprite_sm ? m.sprite_sm_alt : m.sprite_alt)}
                  />
                </td>
                <td>
                  <Link
                    className="move-link"
                    to={'/search?q=' + encodeURIComponent(m.name)}
                  >
                    {m.label || pokemonDisplayName(m.name)}
                  </Link>
                </td>
                <td>
                  {m.type1 ? <TypeBadge type={m.type1} /> : <span className="mon-none">—</span>}
                </td>
                <td>
                  {m.type2 ? <TypeBadge type={m.type2} /> : <span className="mon-none">—</span>}
                </td>
                {showHidden && (
                  <td>
                    {m.hidden ? (
                      <span className="hidden-tag">Hidden</span>
                    ) : (
                      <span className="mon-none">—</span>
                    )}
                  </td>
                )}
              </tr>
            ))}
            <RowSpacer height={vr.padBottom} cols={showHidden ? 6 : 5} />
            {!visible.length && (
              <tr>
                <td colSpan={showHidden ? 6 : 5} className="empty">
                  No Pokémon match that filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
