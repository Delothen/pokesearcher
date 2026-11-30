import { cap, tcClass, multLabel } from '../lib/shared';

// Damage taken from each attacking type, as a grid of coloured chips.
// `types` are this Pokémon's (deduplicated) types; `chart` maps attacking
// type -> {defence type: multiplier}.
export function TypeChart({
  types,
  chart,
}: {
  types: string[];
  chart: Record<string, Record<string, number>>;
}) {
  const seen: Record<string, boolean> = {};
  const uniq = (types || []).map((t) => String(t || '').toLowerCase()).filter((t) => {
    if (!t || seen[t]) return false;
    seen[t] = true;
    return true;
  });

  return (
    <div className="tc-grid">
      {Object.keys(chart || {}).map((atk) => {
        let m = 1;
        uniq.forEach((t) => {
          const v = chart[atk][t];
          if (v !== undefined) m *= v;
        });
        return (
          <div className="tc-cell" key={atk}>
            <span className={'type-badge type-' + atk}>{cap(atk)}</span>
            <b className={'tc-mult ' + tcClass(m)}>{multLabel(m)}×</b>
          </div>
        );
      })}
    </div>
  );
}
