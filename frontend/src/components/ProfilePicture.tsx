import { Link } from 'react-router';
import { useAuth } from '../context/AuthContext';

// The profile button in the top-right corner.
//
//   logged out  → a small "Sign up" pill that goes to /register
//   logged in   → the user's avatar (or a person silhouette) that goes to
//                 /profile, where the picture is set/changed/removed
//
// The actual file-picker lives on the profile page; this is just the
// entry point.
export function ProfilePicture() {
  const { user, avatar } = useAuth();

  if (!user) {
    return (
      <Link to="/register" className="profile-pic-signup">
        Sign up
      </Link>
    );
  }

  return (
    <Link
      to="/profile"
      className="profile-pic"
      aria-label="Your profile"
      title={user}
    >
      {avatar ? (
        <img src={avatar} alt={user} />
      ) : (
        // a simple person silhouette for the empty state
        <svg
          width="24"
          height="24"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          aria-hidden="true"
        >
          <circle cx="12" cy="8" r="3.5" />
          <path d="M5 20c0-3.9 3.1-7 7-7s7 3.1 7 7" />
        </svg>
      )}
    </Link>
  );
}
