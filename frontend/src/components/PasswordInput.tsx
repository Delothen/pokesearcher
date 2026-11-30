import { useState } from 'react';

// A password field with an inline show/hide ("eye") toggle. It renders as a
// normal (asterisked) password field by default; clicking the eye swaps it to
// plain text so the user can see what they typed.
export function PasswordInput({
  value,
  onChange,
  placeholder,
  ariaLabel,
}: {
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  ariaLabel: string;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="profile-pw-wrap">
      <input
        type={show ? 'text' : 'password'}
        className="profile-name-input"
        value={value}
        placeholder={placeholder}
        aria-label={ariaLabel}
        autoComplete="off"
        onChange={(e) => onChange(e.target.value)}
      />
      <button
        type="button"
        className="profile-pw-toggle"
        onClick={() => setShow((s) => !s)}
        aria-label={show ? 'Hide password' : 'Show password'}
        title={show ? 'Hide' : 'Show'}
      >
        {show ? (
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
            stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z" />
            <circle cx="12" cy="12" r="3" />
          </svg>
        ) : (
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none"
            stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z" />
            <circle cx="12" cy="12" r="3" />
            <path d="M3 3l18 18" />
          </svg>
        )}
      </button>
    </div>
  );
}

// The password rules the server enforces on sign-up and on a password change.
// Exported so the sign-up and profile pages show the same live checklist.
interface PasswordRule {
  label: string;
  ok: (pw: string) => boolean;
}
const PASSWORD_RULES: PasswordRule[] = [
  { label: 'At least 8 characters', ok: (pw) => pw.length >= 8 },
  { label: 'A letter', ok: (pw) => /[a-zA-Z]/.test(pw) },
  { label: 'A number', ok: (pw) => /[0-9]/.test(pw) },
  { label: 'A symbol', ok: (pw) => /[^a-zA-Z0-9]/.test(pw) },
];
export const passwordOk = (pw: string) =>
  PASSWORD_RULES.every((r) => r.ok(pw));

// A small live checklist: each rule shows a check when met, a ring when not.
export function PasswordRules({ pw, confirm }: { pw: string; confirm?: string }) {
  return (
    <ul className="profile-pw-rules">
      {PASSWORD_RULES.map((r) => (
        <li key={r.label} className={r.ok(pw) ? 'rule-ok' : 'rule-bad'}>
          {r.ok(pw) ? '✓ ' : '○ '}{r.label}
        </li>
      ))}
      {confirm !== undefined && (
        <li
          className={
            pw && pw === confirm ? 'rule-ok' : 'rule-bad'
          }
        >
          {pw && pw === confirm ? '✓ ' : '○ '}Passwords match
        </li>
      )}
    </ul>
  );
}
