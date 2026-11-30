import { TypeBadge } from './TypeBadge';
import type { CoverageEntry } from '../api/client';

// How a coverage row reads: the label plus what the number means.
const LABEL: Record<CoverageEntry['label'], string> = {
  weak: 'Weak to',
  immune: 'Immune to',
  resistant: 'Resistant to',
};

// The best (lowest) multiplier, shown the way the type chart does.
function multLabel(m: number): string {
  if (m === 0) return '0';
  if (m === 0.5) return '½';
  return String(m);
}

function multClass(m: number): string {
  if (m === 0) return 'tc-0';
  if (m === 0.5) return 'tc-h';
  if (m >= 4) return 'tc-x4';
  return 'tc-x2';
}

// The team's type coverage: one row per attacking type the team is not
// neutral to, worst first. A green/amber/red chip per row, so the coverage
// holes jump out at a glance.
export function CoverageList({ coverage }: { coverage: CoverageEntry[] }) {
  if (!coverage || coverage.length === 0) {
    return (
      <p className="coverage-empty empty">
        No notable coverage — this team takes normal damage from every type.
      </p>
    );
  }
  return (
    <ul className="coverage-list">
      {coverage.map((c) => (
        <li
          key={c.type}
          className={'coverage-row coverage-' + c.label}
        >
          <span className="coverage-label">{LABEL[c.label]}</span>
          <TypeBadge type={c.type} />
          <span className={'coverage-mult ' + multClass(c.best)}>
            ×{multLabel(c.best)}
          </span>
        </li>
      ))}
    </ul>
  );
}
