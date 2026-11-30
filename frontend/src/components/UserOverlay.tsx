import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';

// A small round avatar (or a silhouette when the user has no picture).
export function UserAvatar({
  src,
  name,
  size = 28,
}: {
  src?: string;
  name: string;
  size?: number;
}) {
  return (
    <span
      className="user-avatar"
      style={{ width: size, height: size }}
      aria-hidden="true"
    >
      {src ? (
        <img src={src} alt="" />
      ) : (
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          aria-label={name}
        >
          <circle cx="12" cy="8" r="3.5" />
          <path d="M5 20c0-3.9 3.1-7 7-7s7 3.1 7 7" />
        </svg>
      )}
    </span>
  );
}

// A full-size view of a profile picture. Click anywhere (or press Escape) to
// close it.
export function AvatarViewer({
  src,
  name,
  loadLarge,
  onClose,
}: {
  src: string;
  name: string;
  // Fetches the high-quality copy. The small one is shown straight away and
  // swapped for the large one when it arrives.
  loadLarge?: () => Promise<string>;
  onClose: () => void;
}) {
  const [big, setBig] = useState('');
  const [state, setState] = useState<'loading' | 'ok' | 'failed'>(
    loadLarge ? 'loading' : 'failed',
  );
  const [nat, setNat] = useState(0); // real width of the picture shown
  useEffect(() => {
    let live = true;
    if (loadLarge) {
      loadLarge()
        .then((u) => {
          if (!live) return;
          if (u) { setBig(u); setState('ok'); } else setState('failed');
        })
        .catch(() => { if (live) setState('failed'); });
    }
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // Measure the picture's real size, then show it at the largest whole-number
  // multiple that fits the screen (crisp pixels), or shrunk to fit if bigger.
  const shown = big || src;
  useEffect(() => {
    const im = new Image();
    im.onload = () => setNat(im.naturalWidth);
    im.src = shown;
  }, [shown]);
  const room = Math.min(window.innerWidth, window.innerHeight) * 0.9;
  const scale = nat ? Math.max(1, Math.floor(room / nat)) : 1;
  const px = nat ? Math.min(nat * scale, room) : room;

  return createPortal(
    <div
      className="avatar-viewer"
      role="dialog"
      aria-label={name + ' profile picture'}
      onClick={(e) => {
        e.stopPropagation();
        onClose();
      }}
    >
      {state === 'loading' && <span className="avatar-viewer-note">Loading…</span>}
      {state === 'failed' && (
        <span className="avatar-viewer-note">
          Full-size copy not available (showing the small one)
        </span>
      )}
      {nat > 0 && (
        <span className="avatar-viewer-note" style={{ top: 'auto', bottom: 16 }}>
          {state === 'ok' ? 'Full-size' : 'Small'} copy: {nat}×{nat}
        </span>
      )}
      <img
        hidden={state === 'loading'}
        src={shown}
        alt={name}
        style={{
          width: px,
          height: px,
          imageRendering: nat && px >= nat ? 'pixelated' : 'auto',
        }}
      />
    </div>,
    document.body,
  );
}

// The popup a username opens: picture, name and join date.
export function UserOverlay({
  name,
  avatar,
  joined,
  loadLarge,
  onClose,
}: {
  name: string;
  avatar?: string;
  joined?: string | null;
  loadLarge?: () => Promise<string>;
  onClose: () => void;
}) {
  const [zoom, setZoom] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (zoom) setZoom(false);
      else onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose, zoom]);

  const date = joined ? new Date(joined) : null;
  const joinedText =
    date && !isNaN(date.getTime())
      ? date.toLocaleDateString(undefined, {
          year: 'numeric',
          month: 'long',
          day: 'numeric',
        })
      : 'Unknown';

  return createPortal(
    <div className="confirm-overlay" onClick={onClose}>
      <div
        className="confirm-dialog user-overlay"
        role="dialog"
        aria-modal="true"
        aria-label={name + ' profile'}
        onClick={(e) => e.stopPropagation()}
      >
        {avatar ? (
          <button
            type="button"
            className="avatar-zoom-btn"
            aria-label="View larger picture"
            onClick={() => setZoom(true)}
          >
            <UserAvatar src={avatar} name={name} size={128} />
          </button>
        ) : (
          <UserAvatar src={avatar} name={name} size={128} />
        )}
        {zoom && avatar && (
          <AvatarViewer
            src={avatar}
            name={name}
            loadLarge={loadLarge}
            onClose={() => setZoom(false)}
          />
        )}
        <h2 className="confirm-title">{name}</h2>
        <p className="user-overlay-joined">Joined {joinedText}</p>
        <button type="button" className="btn btn-sm" onClick={onClose}>
          Close
        </button>
      </div>
    </div>,
    document.body,
  );
}
