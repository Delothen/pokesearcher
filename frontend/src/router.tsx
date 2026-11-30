import { createBrowserRouter } from 'react-router';

import { Layout } from './components/Layout';

export const router = createBrowserRouter([
  {
    Component: Layout,
    children: [
      { index: true, lazy: () => import('./pages/HomePage').then((m) => ({ Component: m.HomePage })) },
      { path: 'search', lazy: () => import('./pages/HomePage').then((m) => ({ Component: m.HomePage })) },
      { path: 'moves', lazy: () => import('./pages/MovesPage').then((m) => ({ Component: m.MovesPage })) },
      { path: 'abilities', lazy: () => import('./pages/AbilitiesPage').then((m) => ({ Component: m.AbilitiesPage })) },
      { path: 'natures', lazy: () => import('./pages/NaturesPage').then((m) => ({ Component: m.NaturesPage })) },
      { path: 'items', lazy: () => import('./pages/ItemsPage').then((m) => ({ Component: m.ItemsPage })) },
      { path: 'sprites', lazy: () => import('./pages/SpritesPage').then((m) => ({ Component: m.SpritesPage })) },
      { path: 'compare', lazy: () => import('./pages/ComparePage').then((m) => ({ Component: m.ComparePage })) },
      { path: 'favourites', lazy: () => import('./pages/FavouritesPage').then((m) => ({ Component: m.FavouritesPage })) },
      { path: 'teams', lazy: () => import('./pages/TeamsPage').then((m) => ({ Component: m.TeamsPage })) },
      { path: 'team/builder', lazy: () => import('./pages/TeamBuilderPage').then((m) => ({ Component: m.TeamBuilderPage })) },
      { path: 'community-teams', lazy: () => import('./pages/CommunityTeamsPage').then((m) => ({ Component: m.CommunityTeamsPage })) },
      { path: 'team/shared/:code', lazy: () => import('./pages/SharedTeamPage').then((m) => ({ Component: m.SharedTeamPage })) },
      { path: 'team/link/:data', lazy: () => import('./pages/LinkedTeamPage').then((m) => ({ Component: m.LinkedTeamPage })) },
      { path: 'login', lazy: () => import('./pages/LoginPage').then((m) => ({ Component: m.LoginPage })) },
      { path: 'register', lazy: () => import('./pages/RegisterPage').then((m) => ({ Component: m.RegisterPage })) },
      { path: 'profile', lazy: () => import('./pages/ProfilePage').then((m) => ({ Component: m.ProfilePage })) },
      { path: '*', lazy: () => import('./pages/NotFoundPage').then((m) => ({ Component: m.NotFoundPage })) },
    ],
  },
]);
