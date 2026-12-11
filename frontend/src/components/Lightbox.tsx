import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocation, useNavigate } from 'react-router';
import { gameLabel } from '../lib/games';
import { gameHasShiny } from '../lib/shared';
import { useAuth } from '../context/AuthContext';

export interface LightboxItem {
  game: string;
  url: string;
  shiny?: string;
}

// The popup a sprite is shown in when you click it: the big sprite, a shiny
// toggle (only when the game has a shiny), and a favourite toggle.
export function Lightbox({
  item,
  pokemonName,
  pokemonId,
  shiny,
  setShiny,
  favKind,
  favId,
  favName,
  onClose,
}: {
  item: LightboxItem;
  pokemonName: string;
  pokemonId: string;
  shiny: boolean;
  setShiny: (on: boolean) => void;
  favKind: string;
  favId: string;
  favName: string;
  onClose: () => void;
}) {
  const [wantShiny, setShowShiny] = useState(shiny);
  // a game with no shinies (generation I) always shows the normal sprite
  const showShiny = wantShiny && gameHasShiny(item.game);
  const hasShiny = !!item.shiny;
  const missing = showShiny && !hasShiny;
  const url = showShiny && hasShiny ? item.shiny! : item.url;

  useEffect(() => {
    setShowShiny(shiny);
  }, [item, shiny]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  // Rendered into <body> (not inside the page) so the dimmed backdrop covers
  // the whole screen, header and footer included.
  return createPortal(
    <div className="lightbox" style={{ display: 'flex' }} onClick={onClose}>
      <div className="lightbox-content" onClick={(e) => e.stopPropagation()}>
        <button
          type="button"
          className="lightbox-close"
          aria-label="Close"
          onClick={onClose}
        >
          ✕
        </button>
        <img
          id="lightbox-img"
          src={url}
          alt=""
          hidden={missing}
          decoding="sync"
          className={/\.webp(\?|$)/.test(url) ? 'smooth' : ''}
        />
        {missing && (
          <div className="lightbox-no-shiny">No shiny sprite for this game</div>
        )}
        <div className="lightbox-footer">
          <span className="lightbox-label">
            {pokemonName} · {gameLabel(item.game)}
          </span>
          <div className="lightbox-actions">
            {gameHasShiny(item.game) && (
              <button
                type="button"
                className={'game-btn shiny-sq-btn' + (showShiny ? ' active' : '')}
                title={showShiny ? 'Shiny on — click for normal' : 'Show shiny'}
                aria-label="Shiny"
                aria-pressed={showShiny}
                onClick={() => setShowShiny(!showShiny)}
              >
                ✨
              </button>
            )}
            <Fav
              kind={favKind}
              id={favId + (showShiny && hasShiny ? '-shiny' : '')}
              name={favName}
              sprite={showShiny && hasShiny ? item.shiny : item.url}
              disabled={missing}
            />
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}

// A small self-contained favourite checkbox (the lightbox is rendered outside
// the app tree's normal flow, so it builds its own toggle).
function Fav({
  kind,
  id,
  name,
  sprite,
  disabled,
}: {
  kind: string;
  id: string;
  name: string;
  sprite?: string;
  disabled?: boolean;
}) {
  const { user, isFav, toggleFavourite } = useAuth();
  const navigate = useNavigate();
  const loc = useLocation();
  const [prompt, setPrompt] = useState(false);
  const on = isFav(kind, id);
  const go = (path: string) =>
    navigate(path + '?returnTo=' + encodeURIComponent(loc.pathname + loc.search));

  // Escape closes only this prompt, not the sprite popup behind it.
  useEffect(() => {
    if (!prompt) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        setPrompt(false);
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [prompt]);

  return (
    <>
    <label className="fav-toggle" style={disabled ? { opacity: 0.4 } : undefined}>
      <input
        type="checkbox"
        className="fav-checkbox"
        data-type={kind}
        data-id={id}
        checked={on}
        disabled={disabled}
        onChange={() => {
          if (user) toggleFavourite({ kind, id, name, sprite });
          else setPrompt(true);
        }}
      />
      <span className="toggle-text">{on ? 'Saved' : 'Save'}</span>
      <span className="toggle-slider"></span>
    </label>
    {prompt && createPortal(
      // Above the sprite popup (the confirm overlay's layer is higher).
      <div className="confirm-overlay" onClick={() => setPrompt(false)}>
        <div
          className="confirm-dialog"
          role="alertdialog"
          aria-modal="true"
          onClick={(e) => e.stopPropagation()}
        >
          <h2 className="confirm-title">Log in to save</h2>
          <p className="confirm-msg">
            Saving needs an account. Log in or sign up to keep this sprite.
          </p>
          <div className="confirm-actions">
            <button type="button" className="btn btn-ghost" onClick={() => setPrompt(false)}>
              Cancel
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => go('/register')}>
              Sign up
            </button>
            <button type="button" className="btn" autoFocus onClick={() => go('/login')}>
              Log in
            </button>
          </div>
        </div>
      </div>,
      document.body,
    )}
    </>
  );
}
