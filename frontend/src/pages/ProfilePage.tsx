import { useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { useAuth } from '../context/AuthContext';
import {
  PasswordInput, PasswordRules, passwordOk,
} from '../components/PasswordInput';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { AvatarViewer } from '../components/UserOverlay';
import { api } from '../api/client';
import '../styles/pages/Profile.css';

// Reads an image file and crops it to a centred square. Returns two copies:
//   small — 128×128, compressed (WebP, or PNG where the browser can't make
//           WebP), for the lists and the header;
//   large — full native size (square crop), lossless PNG; JPEG / shrunk only
//           if over the ~2 MB cap, for when the
//           picture is opened full size.
function fileToDataUrls(file: File): Promise<{ small: string; large: string }> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const min = Math.min(img.width, img.height);
        const sx = (img.width - min) / 2;
        const sy = (img.height - min) / 2;
        const draw = (size: number) => {
          const canvas = document.createElement('canvas');
          canvas.width = size;
          canvas.height = size;
          const ctx = canvas.getContext('2d');
          if (!ctx) return null;
          ctx.imageSmoothingQuality = 'high';
          ctx.drawImage(img, sx, sy, min, min, 0, 0, size, size);
          return canvas;
        };
        const little = draw(Math.min(128, min));
        if (!little) {
          reject(new Error('canvas unavailable'));
          return;
        }
        // Large copy: full native resolution (square crop, never resized
        // unless it would blow the size cap).
        const LIMIT = 1900 * 1024;
        let size = min;
        let large = '';
        for (let i = 0; i < 6; i++) {
          const big = draw(size);
          if (!big) { reject(new Error('canvas unavailable')); return; }
          large = big.toDataURL('image/png');
          if (large.length > LIMIT) large = big.toDataURL('image/jpeg', 0.92);
          if (large.length <= LIMIT) break;
          size = Math.floor(size * 0.8);
        }
        resolve({ small: little.toDataURL('image/webp', 0.8), large });
      };
      img.onerror = () => reject(new Error('could not read image'));
      img.src = reader.result as string;
    };
    reader.onerror = () => reject(new Error('could not read file'));
    reader.readAsDataURL(file);
  });
}

// The user's profile page: their name + picture, their email, their password,
// and (in the danger zone) a way to delete the account. Reached from the
// avatar button in the top-right corner.
export function ProfilePage() {
  const {
    user, email, avatar, setAvatar, removeAvatar, logout, renameUser,
    updateEmail, changePassword, deleteAccount,
  } = useAuth();
  const navigate = useNavigate();
  const fileRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [zoomAvatar, setZoomAvatar] = useState(false);
  const [error, setError] = useState('');
  const [ok, setOk] = useState('');

  // ---- username (pencil-edit) ----
  const [editingName, setEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState('');
  const [renaming, setRenaming] = useState(false);
  const [nameErr, setNameErr] = useState('');

  // ---- email (pencil-edit) ----
  const [editingEmail, setEditingEmail] = useState(false);
  const [emailDraft, setEmailDraft] = useState('');
  const [savingEmail, setSavingEmail] = useState(false);

  // ---- password ----
  const [pwCurrent, setPwCurrent] = useState('');
  const [pwNew, setPwNew] = useState('');
  const [pwConfirm, setPwConfirm] = useState('');
  const [changingPw, setChangingPw] = useState(false);
  const [pwErr, setPwErr] = useState('');

  // ---- delete account ----
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const onRename = async () => {
    const next = nameDraft.trim();
    if (!next) {
      setNameErr('Pick a name first.');
      return;
    }
    setRenaming(true);
    setNameErr('');
    setOk('');
    try {
      await renameUser(next);
      setEditingName(false);
      setOk('Username updated.');
    } catch (e) {
      // The API returns field errors as a JSON body ({errors: {username: …}}),
      // attached to the thrown error as `data`. Surface that specific message
      // (offensive / taken / invalid) instead of a generic failure.
      let msg = '';
      const data = (e as { data?: { errors?: Record<string, string | string[]> } })
        ?.data;
      const uerr = data?.errors?.username;
      if (Array.isArray(uerr)) msg = uerr[0];
      else if (typeof uerr === 'string') msg = uerr;
      setNameErr(msg || 'Could not change the username.');
    } finally {
      setRenaming(false);
    }
  };

  const onEmail = async () => {
    const next = emailDraft.trim();
    setSavingEmail(true);
    setError('');
    setOk('');
    try {
      await updateEmail(next);
      setEditingEmail(false);
      setOk('Email updated.');
    } catch (e) {
      let msg = '';
      const data = (e as { data?: { errors?: Record<string, string | string[]> } })
        ?.data;
      const eerr = data?.errors?.email;
      if (Array.isArray(eerr)) msg = eerr[0];
      else if (typeof eerr === 'string') msg = eerr;
      setError(msg || 'That email address is not valid.');
    } finally {
      setSavingEmail(false);
    }
  };

  const onPassword = async () => {
    if (pwNew !== pwConfirm) {
      setPwErr('The new passwords do not match.');
      return;
    }
    if (!passwordOk(pwNew)) {
      setPwErr('The new password does not meet all the rules below.');
      return;
    }
    setChangingPw(true);
    setPwErr('');
    setError('');
    setOk('');
    try {
      await changePassword(pwCurrent, pwNew);
      setPwCurrent('');
      setPwNew('');
      setPwConfirm('');
      setOk('Password changed.');
    } catch (e) {
      let msg = '';
      const data = (e as { data?: { errors?: Record<string, string | string[]> } })
        ?.data;
      const perr = data?.errors?.current ?? data?.errors?.new;
      if (Array.isArray(perr)) msg = perr[0];
      else if (typeof perr === 'string') msg = perr;
      setPwErr(msg || 'Could not change the password.');
    } finally {
      setChangingPw(false);
    }
  };

  const onDelete = async () => {
    setDeleting(true);
    setError('');
    try {
      await deleteAccount();
      navigate('/');
    } catch {
      setDeleting(false);
      setConfirmingDelete(false);
      setError('Could not delete the account. Try again.');
    }
  };

  // Not signed in: send them to the login page.
  if (!user) {
    return (
      <section className="search-section">
        <div className="auth-card">
          <h1>Profile</h1>
          <p className="empty">Log in to view and edit your profile.</p>
          <button
            type="button"
            className="btn"
            onClick={() => navigate('/login')}
          >
            Log in
          </button>
        </div>
      </section>
    );
  }

  const onFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = ''; // allow re-picking the same file
    if (!file) return;
    setBusy(true);
    setError('');
    setOk('');
    try {
      const { small, large } = await fileToDataUrls(file);
      await setAvatar(small, large);
      setOk('Picture updated.');
    } catch {
      setError('Could not set that picture. Try a smaller image.');
    } finally {
      setBusy(false);
    }
  };

  const onRemove = async () => {
    setBusy(true);
    setError('');
    setOk('');
    try {
      await removeAvatar();
      setOk('Picture removed.');
    } catch {
      setError('Could not remove the picture. Try again.');
    } finally {
      setBusy(false);
    }
  };

  const onLogout = async () => {
    await logout();
    navigate('/');
  };

  return (
    <section className="search-section">
      <div className="profile-header">
        <h1>Your profile</h1>
        <button type="button" className="btn btn-ghost" onClick={onLogout}>
          Log out
        </button>
      </div>
      {zoomAvatar && avatar && (
        <AvatarViewer
          src={avatar}
          name={user}
          loadLarge={() => api.myAvatarLarge().then((r) => r.avatar)}
          onClose={() => setZoomAvatar(false)}
        />
      )}
      <div className="profile-card">
        <div className="profile-avatar-wrap">
          <div className="profile-avatar">
            {avatar ? (
              <button
                type="button"
                className="avatar-zoom-btn"
                aria-label="View larger picture"
                onClick={() => setZoomAvatar(true)}
              >
                <img src={avatar} alt={user} />
              </button>
            ) : (
              <svg
                width="64"
                height="64"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                aria-hidden="true"
              >
                <circle cx="12" cy="8" r="3.5" />
                <path d="M5 20c0-3.9 3.1-7 7-7s7 3.1 7 7" />
              </svg>
            )}
          </div>
          <div className="profile-avatar-actions">
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              hidden
              onChange={onFile}
            />
            <button
              type="button"
              className="btn"
              onClick={() => fileRef.current?.click()}
              disabled={busy}
            >
              {avatar ? 'Change picture' : 'Set picture'}
            </button>
            {avatar && (
              <button
                type="button"
                className="btn btn-ghost"
                onClick={onRemove}
                disabled={busy}
              >
                Remove
              </button>
            )}
          </div>
        </div>

        {/* Username */}
        <div className="profile-details">
          <span className="profile-label">Username</span>
          {editingName ? (
            <div className="profile-edit-name">
              <input
                type="text"
                className="profile-name-input"
                value={nameDraft}
                maxLength={30}
                onChange={(e) => {
                  setNameDraft(e.target.value);
                  setNameErr('');
                }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') onRename();
                  if (e.key === 'Escape') {
                    setEditingName(false);
                    setNameErr('');
                  }
                }}
                autoFocus
              />
              {nameErr && (
                <p className="team-msg team-msg-err" role="alert">{nameErr}</p>
              )}
              <div className="profile-edit-actions">
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={onRename}
                  disabled={renaming}
                >
                  {renaming ? 'Saving…' : 'Save'}
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setEditingName(false);
                    setNameErr('');
                  }}
                  disabled={renaming}
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <div className="profile-value-row">
              <span className="profile-value">{user}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  setNameDraft(user || '');
                  setNameErr('');
                  setEditingName(true);
                }}
              >
                Edit
              </button>
            </div>
          )}
        </div>

        {/* Email */}
        <div className="profile-details">
          <span className="profile-label">Email</span>
          {editingEmail ? (
            <div className="profile-edit-name">
              <input
                type="email"
                className="profile-name-input"
                value={emailDraft}
                placeholder="you@example.com"
                onChange={(e) => setEmailDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') onEmail();
                  if (e.key === 'Escape') setEditingEmail(false);
                }}
                autoFocus
              />
              <div className="profile-edit-actions">
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={onEmail}
                  disabled={savingEmail}
                >
                  {savingEmail ? 'Saving…' : 'Save'}
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setEditingEmail(false)}
                  disabled={savingEmail}
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <div className="profile-value-row">
              <span className="profile-value">{email || 'No email set'}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  setEmailDraft(email || '');
                  setEditingEmail(true);
                }}
              >
                {email ? 'Edit' : 'Add'}
              </button>
            </div>
          )}
        </div>

        {/* Password */}
        <div className="profile-details">
          <span className="profile-label">Password</span>
          <div className="profile-pw-form">
            <PasswordInput
              value={pwCurrent}
              onChange={setPwCurrent}
              placeholder="Current password"
              ariaLabel="Current password"
            />
            <PasswordInput
              value={pwNew}
              onChange={setPwNew}
              placeholder="New password"
              ariaLabel="New password"
            />
            <PasswordInput
              value={pwConfirm}
              onChange={setPwConfirm}
              placeholder="Confirm new password"
              ariaLabel="Confirm new password"
            />
            <PasswordRules pw={pwNew} confirm={pwConfirm} />
            <div className="profile-edit-actions">
              <button
                type="button"
                className="btn btn-sm"
                onClick={onPassword}
                disabled={changingPw}
              >
                {changingPw ? 'Saving…' : 'Change password'}
              </button>
            </div>
            {pwErr && <p className="team-msg team-msg-err">{pwErr}</p>}
          </div>
        </div>

        {/* Danger zone */}
        <div className="profile-details profile-danger">
          <span className="profile-label">Delete account</span>
          <div className="profile-value-row">
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() => setConfirmingDelete(true)}
            >
              Delete account
            </button>
          </div>
          <ConfirmDialog
            open={confirmingDelete}
            title="Delete your account?"
            message="This deletes your account, your saved teams, and any teams you posted to Community Teams. This cannot be undone."
            confirmLabel={deleting ? 'Deleting…' : 'Delete account'}
            busy={deleting}
            onConfirm={onDelete}
            onCancel={() => setConfirmingDelete(false)}
          />
        </div>

      </div>

      {ok && <p className="team-msg team-msg-ok">{ok}</p>}
      {error && <p className="team-msg team-msg-err">{error}</p>}
    </section>
  );
}
