import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from 'react';
import type { ReactNode } from 'react';
import { api, type Favourite } from '../api/client';
import {
  readLastSearches, writeLastSearches,
  type LastSearch, type LastSearches,
} from '../lib/lastSearch';

interface AuthState {
  user: string | null;
  ready: boolean;
  favourites: Favourite[];
  favKeys: Set<string>;
  avatar: string;
  email: string;
  login: (username: string, password: string) => Promise<void>;
  register: (username: string, password: string, email?: string) => Promise<void>;
  logout: () => Promise<void>;
  toggleFavourite: (f: { kind: string; id: string; name: string; sprite?: string }) => void;
  isFav: (kind: string, id: string) => boolean;
  // Set or clear the profile picture (a base64 data URL).
  setAvatar: (avatar: string, avatarLarge?: string) => Promise<void>;
  removeAvatar: () => Promise<void>;
  // Change the account's username (re-runs the offensive/taken checks).
  renameUser: (username: string) => Promise<void>;
  // Set (or clear) the account's email address.
  updateEmail: (email: string) => Promise<void>;
  // Change the password (server checks current + strength rules).
  changePassword: (current: string, newpw: string) => Promise<void>;
  // Delete the account and everything that belongs to it.
  deleteAccount: () => Promise<void>;
  // The last search the user performed (§30). For a signed-in user this is the
  // server-stored value; for an anonymous visitor it is the localStorage one.
  lastSearches: LastSearches;
  // Record the most recent search. Signed-in: saved to the account (so it
  // survives other devices/sessions); anonymous: kept in localStorage.
  recordLastSearch: (s: LastSearch) => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [favourites, setFavourites] = useState<Favourite[]>([]);
  const [avatar, setAvatarState] = useState('');
  const [email, setEmailState] = useState('');
  // The last search (§30). Seeded from sessionStorage so an anonymous visitor
  // sees theirs immediately; when signed in it is replaced by the server value
  // (which is the source of truth for logged-in accounts).
  const [lastSearches, setLastSearches] = useState<LastSearches>(readLastSearches);
  const lastRef = useRef<LastSearches>(lastSearches);
  lastRef.current = lastSearches;

  // Fetch the last search from the right place for the current auth state: the
  // account's server record when signed in, sessionStorage when not.
  const loadLastSearch = useCallback(async (loggedIn: boolean) => {
    if (loggedIn) {
      try {
        const s = await api.getLastSearch();
        setLastSearches(
          s.searches ?? (s.kind && s.name ? { [s.kind]: s.name } : {}));
        return;
      } catch {
        /* fall through to the browser copy */
      }
    }
    setLastSearches(readLastSearches());
  }, []);

  const loadFavourites = useCallback(async () => {
    try {
      const favs = await api.favourites();
      setFavourites(favs);
    } catch {
      // not logged in (401) or a transient error: just no favourites
      setFavourites([]);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      // Prime the CSRF cookie first: the login/register/favourite POSTs need
      // it, and the pure-JSON API never renders {% csrf_token %} on its own.
      try {
        await api.csrf();
      } catch {
        /* the POSTs will surface the real error */
      }
      let loggedIn = false;
      try {
        const me = await api.me();
        if (!cancelled && me.is_authenticated && me.username) {
          loggedIn = true;
          setUser(me.username);
          setAvatarState(me.avatar || '');
          setEmailState(me.email || '');
          await loadFavourites();
        }
      } catch {
        /* anonymous */
      }
      // Restore the last search from the right store for this auth state.
      if (!cancelled) await loadLastSearch(loggedIn);
      if (!cancelled) setReady(true);
    })();
    return () => { cancelled = true; };
  }, [loadFavourites, loadLastSearch]);

  const login = useCallback(async (username: string, password: string) => {
    await api.login(username, password);
    setUser(username);
    await loadFavourites();
    // Re-fetch so the stored profile picture (if any) and email show up.
    try {
      const me = await api.me();
      setAvatarState(me.avatar || '');
      setEmailState(me.email || '');
    } catch {
      setAvatarState('');
      setEmailState('');
    }
    // Now signed in: the account's server-stored last search is the one to show.
    await loadLastSearch(true);
  }, [loadFavourites, loadLastSearch]);

  const register = useCallback(async (username: string, password: string, email?: string) => {
    await api.register(username, password, email);
    setUser(username);
    setAvatarState('');
    setEmailState(email || '');
    await loadFavourites();
    // A brand-new account has no stored last search; show an empty one.
    await loadLastSearch(true);
  }, [loadFavourites, loadLastSearch]);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      /* ignore */
    }
    setUser(null);
    setFavourites([]);
    setAvatarState('');
    setEmailState('');
    // the team builder's in-progress work belongs to the account that left
    try {
      sessionStorage.removeItem('ps-team-work');
      sessionStorage.removeItem('ps-team-draft');
    } catch {
      /* ignore */
    }
    // Back to the anonymous store: the browser's sessionStorage copy.
    setLastSearches(readLastSearches());
  }, []);

  const setAvatar = useCallback(async (dataUrl: string, large?: string) => {
    const res = await api.setAvatar(dataUrl, large);
    setAvatarState(res.avatar);
  }, []);

  const removeAvatar = useCallback(async () => {
    await api.removeAvatar();
    setAvatarState('');
  }, []);

  // Change the account's username. The server validates it (offensive /
  // taken); on success we update the local state so every place that shows
  // the name (top bar, profile page, …) refreshes.
  const renameUser = useCallback(async (username: string) => {
    const res = await api.updateUsername(username);
    setUser(res.username);
  }, []);

  // Set (or clear) the account's email. The server stores it; we mirror it in
  // state so the profile page shows it without a reload.
  const updateEmail = useCallback(async (email: string) => {
    const res = await api.updateEmail(email);
    setEmailState(res.email);
  }, []);

  // Change the password. The server re-checks the current password and the
  // strength rules, so a failure here carries a field error in `err.data`.
  const changePassword = useCallback(async (current: string, newpw: string) => {
    await api.changePassword(current, newpw);
  }, []);

  // Delete the account (and its teams / community posts / favourites). After
  // this the session is gone, so clear the local "signed in" state.
  const deleteAccount = useCallback(async () => {
    await api.deleteAccount();
    setUser(null);
    setFavourites([]);
    setAvatarState('');
    setEmailState('');
    // The account (and its stored last search) is gone: fall back to the
    // browser copy for the now-anonymous visitor.
    setLastSearches(readLastSearches());
  }, []);

  // Record the most recent search (§30). Signed-in users store it on the
  // account (server-side, so it follows them across devices/sessions);
  // anonymous visitors keep it in sessionStorage. The local state is updated
  // immediately so the "Last" chip refreshes without waiting on the network.
  const recordLastSearch = useCallback((s: LastSearch) => {
    const next = { ...lastRef.current, [s.kind]: s.name };
    lastRef.current = next;
    setLastSearches(next);
    if (user) {
      // Best-effort server save: a failure (e.g. a dropped connection) just
      // means the chip shows the value for this session; it is not worth
      // surfacing an error for.
      api.setLastSearch(s.kind, s.name).catch(() => {});
    } else {
      writeLastSearches(next);
    }
  }, [user]);

  const toggleFavourite = useCallback(
    (f: { kind: string; id: string; name: string; sprite?: string }) => {
      const key = f.kind + ':' + f.id;
      const exists = favourites.some(
        (x) => x.kind === f.kind && x.item_id === f.id,
      );
      if (exists) {
        const target = favourites.find(
          (x) => x.kind === f.kind && x.item_id === f.id,
        );
        if (target) {
          api.deleteFavourite(target.id).catch(() => {});
          setFavourites((prev) =>
            prev.filter((x) => !(x.kind === f.kind && x.item_id === f.id)),
          );
        }
      } else {
        setFavourites((prev) => [...prev, {
          id: -1,
          kind: f.kind,
          item_id: f.id,
          name: f.name,
          sprite: f.sprite,
          created: new Date().toISOString(),
        }]);
        api.addFavourite(f).then((created) => {
          setFavourites((prev) =>
            prev.map((x) =>
              x.id === -1 && x.kind === f.kind && x.item_id === f.id
                ? { ...x, id: created.id }
                : x,
            ),
          );
        }).catch(() => {
          // undo the optimistic add
          setFavourites((prev) =>
            prev.filter((x) => !(x.kind === f.kind && x.item_id === f.id)),
          );
        });
      }
    },
    [favourites],
  );

  const favKeys = useMemo(
    () => new Set(favourites.map((f) => f.kind + ':' + f.item_id)),
    [favourites],
  );

  const isFav = useCallback(
    (kind: string, id: string) => favKeys.has(kind + ':' + id),
    [favKeys],
  );

  return (
    <AuthContext.Provider
      value={{
        user, ready, favourites, favKeys, avatar, email,
        login, register, logout, toggleFavourite, isFav,
        setAvatar, removeAvatar, renameUser,
        updateEmail, changePassword, deleteAccount,
        lastSearches, recordLastSearch,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
