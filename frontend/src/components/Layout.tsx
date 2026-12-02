import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router';
import { useTheme } from '../context/ThemeContext';
import { useAuth } from '../context/AuthContext';
import { ProfilePicture } from './ProfilePicture';

const NAV = [
  { to: '/moves', label: 'Moves', key: 'moves' },
  { to: '/abilities', label: 'Abilities', key: 'abilities' },
  { to: '/natures', label: 'Natures', key: 'natures' },
  { to: '/items', label: 'Items', key: 'items' },
  { to: '/sprites', label: 'Sprites', key: 'sprites' },
  { to: '/compare', label: 'Compare', key: 'compare' },
  { to: '/teams', label: 'Team Builder', key: 'teams' },
  { to: '/community-teams', label: 'Community Teams', key: 'community' },
  { to: '/favourites', label: 'Saved', key: 'favourites' },
];

import pokeball from '../assets/pokeball-icon.png';
import luxball from '../assets/luxball-icon.png';
import premier from '../assets/premier-icon.png';
import icon from '../assets/icon-192.png';

export function Layout() {
  const { light, toggle } = useTheme();
  const { favourites, ready } = useAuth();
  const [open, setOpen] = useState(false);
  const location = useLocation();

  // Close the mobile menu after navigating, and on Escape.
  useEffect(() => {
    setOpen(false);
  }, [location.pathname]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  const activeKey = (n: (typeof NAV)[number]) => {
    const p = location.pathname;
    if (n.key === 'favourites') return p === '/favourites';
    if (n.key === 'teams') return p.startsWith('/teams') || p.startsWith('/team/builder');
    if (n.key === 'community') return p.startsWith('/community-teams');
    return p.startsWith(n.to);
  };

  return (
    <>
      <header className={'topbar' + (open ? ' nav-open' : '')}>
        <div className="topbar-left">
          <Link to="/" className="brand" aria-label="PokéSearcher home">
            <img src={icon} alt="" />
            PokéSearcher
          </Link>
          <nav className="main-nav" id="main-nav" aria-label="Main navigation">
            {NAV.map((n) => (
              <NavLink
                key={n.key}
                to={n.to}
                className={activeKey(n) ? 'active' : undefined}
                aria-current={activeKey(n) ? 'page' : undefined}
              >
                {n.label}
                {n.key === 'favourites' && ready && (
                  <>
                    {' '}(<span id="fav-count">{favourites.filter((f) => f.kind !== 'team').length}</span>)
                  </>
                )}
              </NavLink>
            ))}
          </nav>
        </div>
        <div className="topbar-actions">
          <button
            className="theme-toggle"
            onClick={toggle}
            aria-label="Toggle theme"
          >
            <img
              className="ico-dark"
              src={luxball}
              alt="Luxury Ball (dark mode)"
            />
            <img
              className="ico-light"
              src={premier}
              alt="Premier Ball (light mode)"
            />
          </button>
          <ProfilePicture />
          <button
            className="nav-toggle"
            id="nav-toggle"
            type="button"
            aria-label={open ? 'Close menu' : 'Open menu'}
            aria-controls="main-nav"
            aria-expanded={open ? 'true' : 'false'}
            onClick={() => setOpen(!open)}
          >
            <span className="bar"></span>
            <span className="bar"></span>
            <span className="bar"></span>
          </button>
        </div>
      </header>
      <main>
        <Outlet />
      </main>
      <footer className="site-footer">
        <span>
          Data from{' '}
          <a href="https://pokeapi.co" target="_blank" rel="noopener">
            PokeAPI
          </a>
          ,{' '}
          <a
            href="https://bulbapedia.bulbagarden.net"
            target="_blank"
            rel="noopener"
          >
            Bulbapedia
          </a>{' '}
          and{' '}
          <a href="https://pokemonshowdown.com" target="_blank" rel="noopener">
            Pokémon Showdown
          </a>
        </span>
      </footer>
    </>
  );
}
