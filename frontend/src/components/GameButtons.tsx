import type { CSSProperties, ReactNode } from 'react';

interface GameOpt {
  key: string;
  label: string;
}

// A row of game buttons (Sword / Shield, Scarlet / Violet, ...). The active
// one is highlighted; the buttons are drawn newest-first, matching the
// original site.
export function GameButtons({
  games,
  active,
  onSelect,
  prefix = '',
}: {
  games: GameOpt[];
  active: string;
  onSelect: (key: string) => void;
  prefix?: string;
}) {
  if (!games.length) return null;
  return (
    <div className="game-buttons" id={prefix ? `cmp-${prefix}-games` : 'game-buttons'}>
      {games.map((g) => (
        <button
          key={g.key}
          type="button"
          className={'game-btn' + (g.key === active ? ' active' : '')}
          onClick={() => onSelect(g.key)}
        >
          {g.label}
        </button>
      ))}
    </div>
  );
}

// A labelled group of toggle buttons (Forms, Gender), as used beside the
// sprite and in the compare cards.
export function FormToggle({
  label,
  options,
  active,
  onSelect,
  className = '',
  columns,
}: {
  label: string;
  options: { key: string; label: ReactNode; disabled?: boolean }[];
  active: string;
  onSelect: (key: string) => void;
  className?: string;
  // lay the buttons out in a grid of this many columns (rows stack below)
  columns?: number;
}) {
  if (!options.length) return null;
  const buttons = options.map((o) => (
        <button
          key={o.key}
          type="button"
          disabled={o.disabled}
          className={'game-btn form-btn' + (o.key === active ? ' active' : '')}
          onClick={() => onSelect(o.key)}
          title={o.disabled ? 'Not in this game' : undefined}
        >
          {o.label}
        </button>
  ));
  return (
    <div
      className={'form-toggle ' + (columns ? 'form-toggle-grid ' : '') + className}
      role="group"
      aria-label={label}
    >
      <span className="form-toggle-label">{label}</span>
      {columns ? (
        <div
          className="form-grid"
          style={{ ['--form-cols' as string]: columns } as CSSProperties}
        >
          {buttons}
        </div>
      ) : (
        buttons
      )}
    </div>
  );
}
