import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { useAuth } from '../context/AuthContext';

// Sign in. Favourites are tied to an account, so this is the gate before the
// Favourite slider on any other page will save anything. A `?returnTo=`
// parameter (used by the team builder) sends the user back where they were
// heading after they sign in.
export function LoginPage() {
  const { login, user } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const returnTo = params.get('returnTo') || '/';
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  if (user) {
    return (
      <div className="auth-card">
        <h1>You are signed in as {user}</h1>
        <p className="empty">
          Your saved items live on this account.
        </p>
        <Link className="btn" to="/favourites">
          Go to your saved
        </Link>
      </div>
    );
  }

  return (
    <div className="auth-card">
      <h1>Log in</h1>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setBusy(true);
          setError('');
          login(username, password)
            .then(() => navigate(returnTo, { replace: true }))
            .catch((err) => {
              setError(messageFor(err));
              setBusy(false);
            });
        }}
      >
        <label>
          Username or email
          <input
            type="text"
            value={username}
            autoComplete="username"
            required
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            autoComplete="current-password"
            required
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && <p className="form-error">{error}</p>}
        <button type="submit" disabled={busy}>
          {busy ? 'Signing in…' : 'Log in'}
        </button>
        <p className="auth-alt">
          No account yet?{' '}
          <Link to="/register">Create one</Link>
        </p>
      </form>
    </div>
  );
}

function messageFor(err: unknown): string {
  const e = err as { data?: { errors?: Record<string, string[] | string>; detail?: string } };
  if (e?.data?.detail) return e.data.detail;
  if (e?.data?.errors) {
    const first = Object.values(e.data.errors)[0];
    return Array.isArray(first) ? first.join(' ') : String(first);
  }
  return 'Could not log in. Check your username and password.';
}
