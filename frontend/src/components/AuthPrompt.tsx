import { createPortal } from 'react-dom';

// Banner pinned to the top of the screen asking a signed-out visitor to log
// in or sign up before saving or sharing.
export function AuthPrompt({
  onLogin, onSignup, onCancel,
}: {
  onLogin: () => void;
  onSignup: () => void;
  onCancel: () => void;
}) {
  return createPortal(
    <div className="team-save-prompt" role="alert">
      <p>
        Saving or sharing a team needs an account. Log in or sign up and this
        team will be saved to that account.
      </p>
      <div className="team-save-prompt-actions">
        <button type="button" className="btn" onClick={onLogin}>Log in</button>
        <button type="button" className="btn btn-ghost" onClick={onSignup}>Sign up</button>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button>
      </div>
    </div>,
    document.body,
  );
}
