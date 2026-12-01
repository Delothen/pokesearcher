import { useMemo, useState } from 'react';
import { Link } from 'react-router';
import { useAuth } from '../context/AuthContext';
import { cap, spriteChain } from '../lib/shared';
import { slugLabel, type SlugKind } from '../lib/slugLabel';
import { gameLabel } from '../lib/games';
import type { Favourite } from '../api/client';
import '../styles/pages/Favourites.css';

const KIND_LABEL: Record<string, string> = {
  pokemon: 'Pokémon',
  move: 'Moves',
  ability: 'Abilities',
  item: 'Items',
  nature: 'Natures',
  sprite: 'Sprites',
  compare: 'Comparisons',
};

// A favourite's kind as a slugLabel kind (a sprite favourite is a Pokémon).
const FAV_KIND: Record<string, SlugKind> = {
  pokemon: 'pokemon',
  sprite: 'pokemon',
  move: 'move',
  ability: 'ability',
  item: 'item',
  nature: 'ability',
  compare: 'pokemon',
};

// Teams are managed in the Team Builder (and its "My Teams" page), so they are
// deliberately left out of this "Saved" tab — they are not listed here.
const KIND_ORDER = ['pokemon', 'move', 'ability', 'item', 'nature', 'sprite', 'compare'];

// A per-game save has an item_id of "<id>@<game>".
function gameOf(f: Favourite): string {
  if (f.kind === 'compare' || f.kind === 'nature') return '';
  const i = f.item_id.lastIndexOf('@');
  return i === -1 ? '' : f.item_id.slice(i + 1);
}

// A shiny save has an id of "<id>:shiny@<game>" (or "<id>:shiny").
function isShiny(f: Favourite): boolean {
  return f.kind === 'pokemon' && /:shiny(@|$)/.test(f.item_id);
}

// Where a favourite links to: the matching search page.
function linkFor(f: Favourite): string {
  const g = gameOf(f);
  const gp = g ? '&game=' + encodeURIComponent(g) : '';
  switch (f.kind) {
    case 'move':
      return '/moves?q=' + encodeURIComponent(f.name) + gp;
    case 'ability':
      return '/abilities?q=' + encodeURIComponent(f.name) + gp;
    case 'item':
      return '/items?q=' + encodeURIComponent(f.name) + gp;
    case 'nature':
      return '/natures?q=' + encodeURIComponent(f.item_id);
    case 'sprite':
      return '/sprites?q=' + encodeURIComponent(f.name);
    case 'compare': {
      // id is "<a>~<b>" for pokemon, "<mode>:<a>~<b>" for the rest
      const [mode, rest] =
        f.item_id.indexOf(':') !== -1
          ? f.item_id.split(':')
          : ['pokemon', f.item_id];
      const [a, b] = (rest || '').split('~');
      return (
        '/compare?mode=' +
        encodeURIComponent(mode) +
        '&a=' +
        encodeURIComponent(a || '') +
        '&b=' +
        encodeURIComponent(b || '')
      );
    }
    default:
      return (
        '/search?q=' + encodeURIComponent(f.name) + gp +
        (isShiny(f) ? '&shiny=1' : '')
      );
  }
}

export function FavouritesPage() {
  const { user, ready, favourites: allFavourites, toggleFavourite } = useAuth();
  // Teams live in the Team Builder, so any team entries are ignored here.
  const favourites = useMemo(
    () => allFavourites.filter((f) => f.kind !== 'team'),
    [allFavourites],
  );
  const [search, setSearch] = useState('');

  // Computed before the early returns so the hook count is the same on
  // every render (an early return before a hook is a React #310 error once
  // `ready` flips and the later hooks start running).
  const q = search.toLowerCase().trim();
  const groups = useMemo(() => {
    const visible = favourites.filter(
      (f) => !q || f.name.toLowerCase().indexOf(q) !== -1,
    );
    const byKind: Record<string, Favourite[]> = {};
    for (const f of visible) {
      (byKind[f.kind] = byKind[f.kind] || []).push(f);
    }
    return KIND_ORDER.filter((k) => byKind[k]).map((k) => ({
      kind: k,
      items: byKind[k],
    }));
  }, [favourites, q]);

  if (!ready) {
    return <section className="search-section"><p className="empty">Loading…</p></section>;
  }

  if (!user) {
    return (
      <section className="search-section">
        <h1>Your saved items</h1>
        <div className="auth-card">
          <p className="empty">
            Log in to save Pokémon, moves, abilities, items and teams to
            your account.
          </p>
          <Link className="btn" to="/login">Log in</Link>
        </div>
      </section>
    );
  }

  return (
    <section className="search-section">
      <h1>Your saved items</h1>

      {favourites.length > 0 && (
        <div className="search-wrapper fav-search-wrapper">
          <form
            className="search-form"
            onSubmit={(e) => e.preventDefault()}
          >
            <input
              type="text"
              value={search}
              placeholder="Search saved…"
              autoComplete="off"
              onChange={(e) => setSearch(e.target.value)}
            />
            <button type="submit" className="search-submit">Search</button>
          </form>
        </div>
      )}

      {favourites.length === 0 ? (
        <p className="empty">
          You have nothing saved yet. Search and save something.
        </p>
      ) : (
        <>
          <p className="empty" hidden={groups.length > 0}>
            No saved items match. Change the search to see more.
          </p>
          {groups.map((g) => (
            <div className="fav-category" key={g.kind}>
              <h3>{KIND_LABEL[g.kind] || cap(g.kind)}</h3>
              <div className="fav-grid">
                {g.items.map((f) => (
                  <div
                    className="fav-item"
                    key={f.kind + ':' + f.item_id}
                  >
                    <button
                      type="button"
                      className="remove"
                      aria-label="Remove"
                      onClick={() =>
                        toggleFavourite({
                          kind: f.kind,
                          id: f.item_id,
                          name: f.name,
                          sprite: f.sprite,
                        })
                      }
                    >
                      ✕
                    </button>
                    <Link
                      className="fav-link"
                      to={linkFor(f)}
                    >
                      {f.sprite && (
                        <img
                          src={f.sprite}
                          className="fav-card-img"
                          alt={slugLabel(f.name, FAV_KIND[f.kind] || 'pokemon')}
                          loading="lazy"
                          onError={(e) =>
                            spriteChain(e.currentTarget, undefined)
                          }
                        />
                      )}
                      <span className="fav-name">★ {slugLabel(f.name, FAV_KIND[f.kind] || 'pokemon')}</span>
                      {gameOf(f) && (
                        <span className="fav-game">{gameLabel(gameOf(f))}</span>
                      )}
                      {isShiny(f) && <span className="fav-game">Shiny</span>}
                    </Link>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </>
      )}
    </section>
  );
}
