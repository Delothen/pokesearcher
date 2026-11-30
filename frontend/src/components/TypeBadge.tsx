import { cap } from '../lib/shared';

export function TypeBadge({ type }: { type: string }) {
  if (!type) return null;
  return <span className={'type-badge type-' + type}>{cap(type)}</span>;
}

export function TypeBadges({ types }: { types: string[] }) {
  return (
    <div className="types">
      {(types || []).map((t, i) => (
        <TypeBadge key={i} type={t} />
      ))}
    </div>
  );
}
