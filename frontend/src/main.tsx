import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { RouterProvider } from 'react-router/dom';

import { router } from './router';
import { ThemeProvider } from './context/ThemeContext';
import { AuthProvider } from './context/AuthContext';
import { loadAutoGames } from './lib/autoGames';
import './styles/base.css';

loadAutoGames().finally(() => createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ThemeProvider>
      <AuthProvider>
        <RouterProvider router={router} useTransitions={false} />
      </AuthProvider>
    </ThemeProvider>
  </StrictMode>,
));
