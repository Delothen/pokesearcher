import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api } from '../api/client';
import type { PokemonDetail, TeamCoverage, TeamMember } from '../api/client';
import { cap, multLabel, tcClass } from '../lib/shared';
import { ICON_INDEX } from '../lib/showdownIcons';

type Grid = Record<string, (number | null)[]>;
type Info = { name: string; icon: number | null; sprite: string };

const ICON_SHEET = 'https://play.pokemonshowdown.com/sprites/pokemonicons-sheet.png?v22';

const detailCache: Record<string, PokemonDetail['pokemon'] | null> = {};

// Same name the member editor shows for a slot (a held form item switches to
// that form's name), plus Pokémon Showdown's pixel icon for it.
function memberInfo(m: TeamMember, p: PokemonDetail['pokemon'] | null | undefined): Info {
  const form = m.item && p?.forms ? p.forms.find((f) => f.form_item === m.item) : undefined;
  const name = form?.display_name ? form.display_name : cap(m.name);
  const id = (form?.name || m.name).toLowerCase().replace(/[^a-z0-9]/g, '');
  const dex = Number(p?.dex_number ?? p?.id);
  let icon: number | null = ICON_INDEX[id] ?? null;
  if (icon == null && dex > 0 && dex <= 1025) icon = dex;
  return { name, icon, sprite: m.sprite || '' };
}

function Icon({ info }: { info: Info | null }) {
  if (!info) return null;
  if (info.icon == null) {
    return info.sprite ? <img className="ttc-img" src={info.sprite} alt={info.name} loading="lazy" /> : null;
  }
  const x = (info.icon % 12) * 40;
  const y = Math.floor(info.icon / 12) * 30;
  return (
    <span
      className="ttc-icon"
      role="img"
      aria-label={info.name}
      style={{ backgroundImage: `url(${ICON_SHEET})`, backgroundPosition: `-${x}px -${y}px` }}
    />
  );
}

function useMemberInfo(members: (TeamMember | null)[]): (Info | null)[] {
  const key = members.map((m) => (m ? m.name + '|' + (m.item || '') + '|' + (m.shiny ? 1 : 0) : '')).join(',');
  const [, setTick] = useState(0);
  useEffect(() => {
    let cancelled = false;
    members.forEach((m) => {
      if (!m || m.name in detailCache) return;
      detailCache[m.name] = null;
      api.pokemon(m.name)
        .then((d) => { detailCache[m.name] = d?.pokemon || null; if (!cancelled) setTick((t) => t + 1); })
        .catch(() => { delete detailCache[m.name]; });
    });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return members.map((m) => (m ? memberInfo(m, detailCache[m.name]) : null));
}

function Cell({ v }: { v: number | null }) {
  return <b className={'tc-mult ' + tcClass(v as number)}>{multLabel(v as number)}×</b>;
}

// Desktop: a column per type, a row per team slot.
// Mobile (CSS swaps them): a row per type, a column per Pokémon, sprite only.
function CoverageTable({
  grid, members, infos, kind,
}: {
  grid: Grid;
  members: (TeamMember | null)[];
  infos: (Info | null)[];
  kind: 'taken' | 'dealt';
}) {
  const types = Object.keys(grid);
  const rows = members
    .map((m, i) => ({ m, i }))
    .filter((r) => r.m && grid[types[0]]?.[r.i] != null);
  const sprite = (i: number) => <Icon info={infos[i]} />;

  // Every type column is as wide as the widest type name: measure the hidden
  // sizers (natural width) and publish the largest as --ttc-col, which the CSS
  // uses as each column's minimum width.
  const wideRef = useRef<HTMLTableElement>(null);
  useLayoutEffect(() => {
    const t = wideRef.current;
    if (!t) return;
    const measure = () => {
      let max = 0;
      t.querySelectorAll<HTMLElement>('.ttc-sizer').forEach((el) => {
        max = Math.max(max, el.getBoundingClientRect().width);
      });
      // hidden (phone layout) measures 0: keep the CSS fallback
      if (max > 0) t.style.setProperty('--ttc-col', Math.ceil(max) + 'px');
    };
    measure();
    window.addEventListener('resize', measure);
    document.fonts?.ready.then(measure);
    return () => window.removeEventListener('resize', measure);
  }, [types.length]);

  return (
    <div className="ttc-scroll">
      <table ref={wideRef} className={'ttc-table ttc-wide ttc-' + kind}>
        <thead>
          <tr>
            <th className="ttc-slot-head" scope="col">Slot</th>
            {types.map((t) => (
              <th key={t} scope="col">
                {/* Hidden copies of the longest names make every type column
                    as wide as the widest one. */}
                <div className="ttc-head-wrap">
                  <span className={'type-badge type-' + t}>{cap(t)}</span>
                  {WIDEST.map((w) => (
                    <span key={w} className="type-badge ttc-sizer" aria-hidden="true">{w}</span>
                  ))}
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ i }) => (
            <tr key={i}>
              <th className="ttc-slot" scope="row">
                <span className="ttc-slot-num">{i + 1}</span>
                {sprite(i)}
              </th>
              {types.map((t) => (
                <td key={t}><Cell v={grid[t][i]} /></td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <table className={'ttc-table ttc-narrow ttc-' + kind}>
        <thead>
          <tr>
            <th className="ttc-slot-head" scope="col" />
            {rows.map(({ i }) => (
              <th key={i} scope="col" className="ttc-mon-head">
                {sprite(i)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {types.map((t) => (
            <tr key={t}>
              <th scope="row">
                <span className={'type-badge type-' + t}>{cap(t)}</span>
              </th>
              {rows.map(({ i }) => (
                <td key={i}><Cell v={grid[t][i]} /></td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// The team's type coverage in two sections: how much damage each Pokémon
// takes from every type, and how much damage each one deals into every type.
// The longest type names; the widest of them sets every column's width.
const WIDEST = ['Fighting', 'Electric', 'Psychic'];

export function TeamTypeCoverage({
  coverage, members,
}: { coverage: TeamCoverage | null; members: (TeamMember | null)[] }) {
  const infos = useMemberInfo(members);
  if (!coverage || !coverage.taken || !Object.keys(coverage.taken).length) {
    return <p className="empty">Add at least one Pokémon to see the team's coverage.</p>;
  }
  return (
    <div className="ttc">
      <section>
        <h3>Damage taken</h3>
        <CoverageTable grid={coverage.taken} members={members} infos={infos} kind="taken" />
      </section>
      <section>
        <h3>Damage dealt</h3>
        <CoverageTable grid={coverage.dealt || {}} members={members} infos={infos} kind="dealt" />
      </section>
    </div>
  );
}
