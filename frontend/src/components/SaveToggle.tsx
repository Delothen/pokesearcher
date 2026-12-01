import { useAuth } from '../context/AuthContext';
import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { AuthPrompt } from './AuthPrompt';

// The "Save" toggle. Saved items belong to a real account, so a visitor who
// is not signed in is pointed to the login page.
export function SaveToggle({
  kind,
  id,
  name,
  sprite,
  game,
  shiny,
}: {
  kind: string;
  id: string;
  name: string;
  sprite?: string;
  // Saves are per game: the same Pokémon in two games is two saves.
  game?: string;
  // ...and shiny and normal are separate saves too.
  shiny?: boolean;
}) {
  const { user, isFav, toggleFavourite } = useAuth();
  const navigate = useNavigate();
  const loc = useLocation();
  const [prompt, setPrompt] = useState(false);
  const base = shiny ? id + ':shiny' : id;
  const favId = game ? base + '@' + game : base;
  const on = isFav(kind, favId);

  const onClick = () => {
    if (!user) {
      setPrompt(true);
      return;
    }
    toggleFavourite({ kind, id: favId, name, sprite });
  };

  const back = encodeURIComponent(loc.pathname + loc.search);
  return (
    <>
    {prompt && !user && (
      <AuthPrompt
        onLogin={() => navigate('/login?returnTo=' + back)}
        onSignup={() => navigate('/register?returnTo=' + back)}
        onCancel={() => setPrompt(false)}
      />
    )}
    <label className="fav-toggle">
      <input
        type="checkbox"
        className="fav-checkbox"
        data-type={kind}
        data-id={favId}
        checked={on}
        onChange={onClick}
      />
      <span className="toggle-text">{on ? 'Saved' : 'Save'}</span>
      <span className="toggle-slider"></span>
    </label>
    </>
  );
}
