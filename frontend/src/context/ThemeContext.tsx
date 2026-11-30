import {
  createContext, useCallback, useContext, useEffect, useState,
} from 'react';
import type { ReactNode } from 'react';

interface ThemeState {
  light: boolean;
  toggle: () => void;
}

const ThemeContext = createContext<ThemeState>({ light: false, toggle: () => {} });

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [light, setLight] = useState(
    () => localStorage.getItem('pks-theme') === 'light',
  );

  useEffect(() => {
    // The class goes on <html> (so the page canvas / overscroll colour
    // follows the theme) and on <body> (the existing selectors key off it).
    document.documentElement.classList.toggle('light-mode', light);
    document.body.classList.toggle('light-mode', light);
    localStorage.setItem('pks-theme', light ? 'light' : 'dark');
  }, [light]);

  const toggle = useCallback(() => setLight((l) => !l), []);

  return (
    <ThemeContext.Provider value={{ light, toggle }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme() {
  return useContext(ThemeContext);
}
