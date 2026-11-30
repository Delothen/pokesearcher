import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { useAuth } from '../context/AuthContext';
import {
  PasswordInput, PasswordRules, passwordOk,
} from '../components/PasswordInput';

// Create an account. Favourites are tied to an account, so registering signs
// the new user in straight away. A `?returnTo=` parameter (used by the team
// builder) sends the user back where they were heading after they sign up.
export function RegisterPage() {
  const { register, user } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const returnTo = params.get('returnTo') || '/';
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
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
      <h1>Create an account</h1>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setError('');
          if (password !== confirm) {
            setError('The passwords do not match.');
            return;
          }
          if (!passwordOk(password)) {
            setError('The password does not meet all the rules above.');
            return;
          }
          setBusy(true);
          register(username, password, email || undefined)
            .then(() => navigate(returnTo, { replace: true }))
            .catch((err) => {
              setError(messageFor(err));
              setBusy(false);
            });
        }}
      >
        <label>
          Username
          <input
            type="text"
            value={username}
            autoComplete="username"
            maxLength={30}
            required
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label>
          Email (optional)
          <input
            type="email"
            value={email}
            autoComplete="email"
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          Password
          <PasswordInput
            value={password}
            onChange={setPassword}
            placeholder="A letter, a number and a symbol"
            ariaLabel="Password"
          />
        </label>
        <label>
          Confirm password
          <PasswordInput
            value={confirm}
            onChange={setConfirm}
            placeholder="Type the password again"
            ariaLabel="Confirm password"
          />
        </label>
        <PasswordRules pw={password} confirm={confirm} />
        {error && <p className="form-error">{error}</p>}
        <button type="submit" disabled={busy}>
          {busy ? 'Creating account…' : 'Create account'}
        </button>
        <p className="auth-alt">
          Already have an account?{' '}
          <Link to="/login">Log in</Link>
        </p>
      </form>
    </div>
  );
}

function messageFor(err: unknown): string {
  const e = err as {
    data?: { errors?: Record<string, string[] | string>; detail?: string };
  };
  if (e?.data?.detail) return e.data.detail;
  if (e?.data?.errors) {
    const first = Object.values(e.data.errors)[0];
    return Array.isArray(first) ? first.join(' ') : String(first);
  }
  return 'Could not create the account. Try a different username.';
}
