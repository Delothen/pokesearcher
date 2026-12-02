import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router';
import { api, type MoveMeta } from '../api/client';
import { cap, fmtPriority, prettyName } from '../lib/shared';
import { FilterBar } from './FilterBar';
import { RowSpacer, useVirtualRows } from '../lib/useVirtualRows';
import { TypeBadge } from './TypeBadge';

export interface MoveRow {
  name: string;
  vg: string;
  level: string;
}

const CHUNK = 40;

// A Pokémon's moves for a game: a searchable, filterable table. The type /
// category / power / accuracy / priority cells fill in lazily as the visible
// moves are looked up in chunks (ported from the original pksMoveMeta).
export function MovesTable({
  rows,
  gen,
  headerExtra,
}: {
  rows: MoveRow[];
  gen: string;
  // Optional content drawn on the right of the "Moves" heading (e.g. a Save
  // toggle), so it shares the line with the title.
  headerExtra?: ReactNode;
}) {
  const [search, setSearch] = useState('');
  const [allowed, setAllowed] = useState<Set<string> | null>(null);
  const [meta, setMeta] = useState<Record<string, MoveMeta>>({});
  const asked = useRef<Record<string, boolean>>({});

  // Power / accuracy / PP / type differ between games, so the lookup is
  // redone (and the cache dropped) when the selected game changes.
  const metaGame = useRef(gen);
  if (metaGame.current !== gen) {
    metaGame.current = gen;
    asked.current = {};
  }
  useEffect(() => {
    setMeta({});
  }, [gen]);

  const srch = search.toLowerCase().trim().replace(/\s+/g, '-');
  const visible = useMemo(
    () =>
      rows.filter((r) => {
        if (gen && r.vg !== gen) return false;
        if (srch && r.name.indexOf(srch) === -1) return false;
        if (allowed && !allowed.has(r.name)) return false;
        return true;
      }),
    [rows, gen, srch, allowed],
  );

  // Only the rows near the screen are rendered, and only those get their
  // metadata looked up.
  const vr = useVirtualRows<HTMLTableSectionElement>({ count: visible.length, estimate: 44 });
  const shown = useMemo(
    () => visible.slice(vr.first, vr.last),
    [visible, vr.first, vr.last],
  );

  // Fetch metadata for the moves on screen, in chunks of CHUNK.
  useEffect(() => {
    const names: string[] = [];
    for (const r of shown) {
      if (!meta[r.name] && !asked.current[r.name]) names.push(r.name);
    }
    if (!names.length) return;
    for (let i = 0; i < names.length; i += CHUNK) {
      const chunk = names.slice(i, i + CHUNK);
      chunk.forEach((n) => { asked.current[n] = true; });
      api
        .moveMeta(chunk, gen)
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
          chunk.forEach((n) => { delete asked.current[n]; });
        });
    }
  }, [shown, meta, gen]);

  const onFiltered = (list: { name: string }[]) => {
    setAllowed(new Set(list.map((x) => x.name)));
  };

  return (
    <section className="cmp-section moves-section">
      <div className="moves-section-head">
        <h3>Moves</h3>
        {headerExtra}
      </div>
      <div className="search-wrapper mon-search-wrapper">
        <form
          className="search-form"
          onSubmit={(e) => e.preventDefault()}
        >
          <FilterBar
            kind="move"
            items={rows.map((r) => ({ name: r.name }))}
            onChange={onFiltered}
          />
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
        <table className="moves-table mon-moves">
          <thead>
            <tr>
              <th>Move</th>
              <th>
                <span className="hide-mobile">Level</span>
                <span className="show-mobile">Lvl.</span>
              </th>
              <th>Type</th>
              <th>Cat.</th>
              <th>Power</th>
              <th>Acc.</th>
              <th>PP</th>
              <th>Pri.</th>
            </tr>
          </thead>
          <tbody ref={vr.ref}>
            <RowSpacer height={vr.padTop} cols={8} />
            {shown.map((r, k) => {
              const i = vr.first + k;
              const m = meta[r.name];
              return (
                <tr key={r.name + r.vg + i} className="move-row" data-vrow>
                  <td>
                    <Link
                      className="move-link"
                      to={'/moves?q=' + encodeURIComponent(r.name)}
                    >
                      {prettyName(r.name)}
                    </Link>
                  </td>
                  <td>{r.level}</td>
                  <td>{m?.type ? <TypeBadge type={m.type} /> : '—'}</td>
                  <td>
                    {m?.category ? (
                      <span className={'mm-cat-' + m.category}>
                        {cap(m.category)}
                      </span>
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>{m?.power == null ? '—' : m.power}</td>
                  <td>{m?.accuracy == null ? '—' : m.accuracy}</td>
                  <td>{m?.pp == null ? '—' : m.pp}</td>
                  <td>{m?.priority == null ? '—' : fmtPriority(m.priority)}</td>
                </tr>
              );
            })}
            <RowSpacer height={vr.padBottom} cols={8} />
            {!visible.length && (
              <tr>
                <td colSpan={8} className="empty">
                  No move data for this game.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
