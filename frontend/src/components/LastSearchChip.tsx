import { Link } from 'react-router';
import { useAuth } from '../context/AuthContext';
import {
  lastSearchKindLabel, lastSearchRoute, parseCompareName,
} from '../lib/lastSearch';
import { slugLabel, type SlugKind } from '../lib/slugLabel';

// The "Last: <name>" chip for the "last search" feature (§30). It sits just
// under a page's search bar and jumps back to the most recent thing the user
// looked up in one click. It reads the current last search from the auth
// context (server-stored when signed in, sessionStorage when not), so it
// always shows the right value for the current auth state.
//
// `kind` limits the chip to the page that matches the last search's kind (the
// home page is "pokemon"), so a last Pokémon search never shows up on the
// Moves page, for example. `visible` is the page's "is anything being shown?"
// signal — the chip only appears when that page is empty, never on top of a
// result. It renders nothing when either condition is not met.
export function LastSearchChip({
  kind,
  visible,
}: {
  kind: string;
  visible: boolean;
}) {
  const { lastSearches } = useAuth();
  // Each tab shows its own last search, not just the latest one overall.
  const lastKind = kind;
  const name = lastSearches[kind];
  if (!name) return null;
  if (!visible) return null;

  const to = lastSearchRoute({ kind: lastKind, name });
  if (!to) return null;
  // Every kind shows the display naming with no dashes: a Pokémon (or its
  // sprite) in the form naming ("Tatsugiri (Curly)"), a move / ability / item
  // space-joined ("Acid Downpour (Physical)").
  const nameKind: SlugKind =
    lastKind === 'move' ? 'move'
      : lastKind === 'ability' ? 'ability'
        : lastKind === 'item' ? 'item'
          : 'pokemon';
  let label = slugLabel(name, nameKind);
  if (lastKind === 'compare') {
    const c = parseCompareName(name);
    const k: SlugKind = c.mode === 'nature' ? 'ability' : (c.mode as SlugKind);
    label = slugLabel(c.a, k) + ' vs ' + slugLabel(c.b, k);
  }

  return (
    <p className="last-search">
      <span>Last {lastSearchKindLabel(lastKind)}:</span>{' '}
      <Link to={to}>{label}</Link>
    </p>
  );
}
